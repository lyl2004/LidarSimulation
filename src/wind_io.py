"""Standard-library-only bridge; safe to import in the GUI environment."""
import csv
import hashlib
import json
import math
from pathlib import Path

# Include the echo-SNR precheck policy in cached request identities.
ALGORITHM_VERSION = 'wind-receiver-13'
# Same amplitude-SNR criterion as lidar_1d_simulation.snr_curve_summary.
ECHO_MIN_SNR_DB = 20.0 * math.log10(3.0)
MODES = {
    'unified_event_mode': '同一事件源（理想单距离）',
    'matlab_compat_corrected': 'MATLAB 修正版（显式光子率）',
}
SCENES = {
    'radiation_fog': '辐射雾', 'advection_fog': '平流雾',
    'light_rain': '小雨', 'moderate_rain': '中雨', 'heavy_rain': '大雨',
    'urban_industrial_haze': '城市/工业型霾', 'rural_continental_haze': '乡村/大陆背景型霾',
    'dust_desert_haze': '沙尘型霾', 'maritime_haze': '海洋性霾',
    'layered_atmosphere': '分层大气',
}
DEFAULTS = dict(reference_mhz=80.0, velocity_m_s=5.0, lo_power_w=1e-10,
                background_power_w=1e-12, visibility=1.0, split=0.5,
                dt_ns=0.5, window_ns=200.0, prf_hz=1000.0, pulses=2000,
                efficiency=0.6, dead_ns=10.0, dark_hz=100.0,
                afterpulse_probability=0.01, afterpulse_tau_ns=50.0,
                max_lag_ns=500.0, seed=20260917, search_min_mhz=20.0,
                search_max_mhz=160.0, min_snr_db=-6.0,
                wavelength_nm=1550.0, local_rate_hz=1e5,
                signal_rate_hz=1e5, doppler_random_std_m_s=2.0,
                doppler_broadening_std_m_s=4.0, event_gate_ns=500.0,
                event_dead_ns=50.0, detector_load_limit=8.0,
                auto_attenuation=1, attenuation_target_fraction=0.8,
                attenuation_max_db=80.0)

COMPAT_DEFAULTS = dict(noise_amp=0.002, afterpulse_min=1e-6)


def mode_defaults(mode):
    if mode not in MODES:
        raise ValueError('未知接收器模式')
    values = dict(DEFAULTS)
    if mode != 'unified_event_mode':
        values.update(COMPAT_DEFAULTS, reference_mhz=80.0, velocity_m_s=10.0,
                      efficiency=0.35, dead_ns=30.0,
                      afterpulse_probability=0.3, afterpulse_tau_ns=100.0,
                      dark_hz=5.0, prf_hz=10000.0, event_gate_ns=500.0,
                      event_dead_ns=50.0, search_min_mhz=10.0,
                      search_max_mhz=210.0)
    if mode == 'matlab_compat_corrected':
        # Match simulation_fft_end.m: 5 us FFT record and a 500 ns SPAD
        # receive gate used by its single_pulse() histogram.
        values.update(window_ns=5000.0, pulses=200, max_lag_ns=500.0)
    return values


def dynamic_local_rate(signal_rate, background_rate, settings):
    """Bound peak primary-arrival rate times each chain's recovery interval.

    The limit is a model-calibrated margin, not a bound on afterpulse counts or
    a calibrated accuracy guarantee. Each compatibility channel receives the
    full optical mean; there is no implicit 50/50 split here.
    """
    dt = settings['dt_ns'] * 1e-9
    recovery = max(1, int(math.floor(settings['dead_ns'] / settings['dt_ns'] + 0.5)),
                   int(math.floor(settings['event_dead_ns'] / settings['dt_ns'] + 0.5))) * dt
    limit = settings['detector_load_limit']
    efficiency, visibility = settings['efficiency'], settings['visibility']
    target = signal_rate + background_rate if signal_rate > 0 else 0.0

    def load(rate):
        peak = rate + signal_rate + background_rate + 2 * visibility * math.sqrt(rate * signal_rate)
        return (efficiency * peak + settings['dark_hz']) * recovery

    baseline = load(0.0)
    # Offline calibration found recovery artifacts when almost no LO budget
    # remains. Reserve 5% of the peak budget before permitting a measurement.
    baseline_limit = .95 * limit
    overloaded = baseline >= baseline_limit
    if overloaded or efficiency == 0 or visibility == 0:
        actual = 0.0
    elif load(target) <= limit:
        actual = target
    else:
        lo, hi = 0.0, target
        for _ in range(60):
            mid = (lo + hi) * 0.5
            if load(mid) <= limit:
                lo = mid
            else:
                hi = mid
        actual = lo
    mean = actual + signal_rate + background_rate
    return dict(target_local_rate_hz=target, local_photon_rate_hz=actual,
                limited=actual < target, overloaded=overloaded,
                peak_load=load(actual), baseline_load=baseline, load_limit=limit,
                baseline_load_limit=baseline_limit, reserve_fraction=.05,
                recovery_s=recovery,
                modulation_depth=2 * visibility * math.sqrt(actual * signal_rate) / mean if mean else 0.0)


def attenuate_receive(signal_rate, background_rate, settings):
    """Ideal common receive-arm attenuation before LO mixing and Poisson draws.

    Background is assumed to enter through the same receive path as signal.
    Dark events, QE, LO and source metadata are never attenuated here.
    """
    before = dynamic_local_rate(signal_rate, background_rate, settings)
    transmission, status = 1.0, 'bypass'
    target_load = settings['attenuation_target_fraction'] * settings['detector_load_limit']
    if settings['auto_attenuation'] and before['overloaded']:
        recovery = before['recovery_s']
        budget = target_load - settings['dark_hz'] * recovery
        target_local = before['target_local_rate_hz']
        matched_peak = (signal_rate + background_rate + target_local
                        + 2 * settings['visibility'] * math.sqrt(signal_rate * target_local))
        optical_load = settings['efficiency'] * matched_peak * recovery
        if budget <= 0 or optical_load <= 0:
            status = 'unrecoverable'
        else:
            required = min(1.0, budget / optical_load)
            minimum = 10 ** (-settings['attenuation_max_db'] / 10)
            transmission = max(minimum, required)
            status = 'range_limit' if required < minimum else 'applied'
    # Preserve the original floating-point path exactly when bypassed.
    signal = signal_rate if transmission == 1 else signal_rate * transmission
    background = background_rate if transmission == 1 else background_rate * transmission
    control = before if transmission == 1 else dynamic_local_rate(signal, background, settings)
    diagnostic = dict(status=status, transmission=transmission,
        attenuation_db=-10 * math.log10(transmission), target_peak_load=target_load,
        max_attenuation_db=settings['attenuation_max_db'],
        raw_signal_photon_rate_hz=signal_rate, raw_background_photon_rate_hz=background_rate,
        signal_photon_rate_hz=signal, background_photon_rate_hz=background,
        baseline_load_before=before['baseline_load'])
    return signal, background, control, diagnostic


def receive_photon_plan(source, settings):
    """Shared stdlib receive plan for GUI previews and both numerical chains."""
    p = {**mode_defaults('matlab_compat_corrected'), **settings}
    for key in ('dt_ns', 'detector_load_limit'):
        if not math.isfinite(float(p[key])) or p[key] <= 0:
            raise ValueError(f'{key} 必须为有限正数')
    for key in ('dead_ns', 'event_dead_ns', 'dark_hz', 'background_power_w'):
        if not math.isfinite(float(p[key])) or p[key] < 0:
            raise ValueError(f'{key} 必须为有限非负数')
    for key in ('efficiency', 'visibility'):
        if not math.isfinite(float(p[key])) or not 0 <= p[key] <= 1:
            raise ValueError(f'{key} 必须在 0～1 内')
    energy = 6.62607015e-34 * 299792458.0 / source['wavelength_m']
    signal, background, control, attenuation = attenuate_receive(
        source['signal_power_w'] / energy, p['background_power_w'] / energy, p)
    # Solve the peak-load quadratic in sqrt(LO), using the same recovery
    # interval and incident rates as automatic matching (after receive loss).
    budget = ((p['detector_load_limit'] / control['recovery_s'] - p['dark_hz'])
              / p['efficiency'] if p['efficiency'] > 0 else 0.0)
    root = math.sqrt(max(0.0, budget - signal - background
                         + p['visibility'] ** 2 * signal))
    max_local = max(0.0, root - p['visibility'] * math.sqrt(signal)) ** 2
    control['max_local_rate_hz'] = max_local
    override = p.get('local_rate_override_hz')
    if override is not None:
        override = float(override)
        if not math.isfinite(override) or override <= 0:
            raise ValueError('本振光子率必须为有限正数；清空输入可恢复自动匹配')
        peak = (override + signal + background
                + 2 * p['visibility'] * math.sqrt(override * signal))
        load = (p['efficiency'] * peak + p['dark_hz']) * control['recovery_s']
        if load > p['detector_load_limit'] * (1 + 1e-12):
            raise ValueError(f'手动本振光子率超出当前负荷上限（最大约 {max_local:.6g} cps），请减小输入')
        control.update(local_photon_rate_hz=override, peak_load=load, limited=False,
                       modulation_depth=2 * p['visibility'] * math.sqrt(override * signal)
                       / (override + signal + background))
    return signal, background, control, attenuation


def photon_recommendation(source, settings):
    """Offer a broad exploration range; it is not an accuracy guarantee."""
    automatic = {key: value for key, value in settings.items()
                 if key != 'local_rate_override_hz'}
    signal, _, control, attenuation = receive_photon_plan(source, automatic)
    matched = control['local_photon_rate_hz']
    available = (matched > 0 and not control['overloaded']
                 and attenuation['status'] not in ('range_limit', 'unrecoverable'))
    upper = min(matched * 4, control['max_local_rate_hz'] * (1 - 1e-12)) if available else None
    if upper is not None:
        # Round down to the four significant digits shown in the GUI, so
        # typing the displayed upper endpoint cannot exceed the load limit.
        scale = 10 ** (3 - math.floor(math.log10(upper)))
        upper = math.floor(upper * scale) / scale
    return dict(matched_rate_hz=matched,
                lower_rate_hz=matched * .25 if available else None,
                upper_rate_hz=upper,
                source_signal_rate_hz=attenuation['raw_signal_photon_rate_hz'],
                receive_signal_rate_hz=signal,
                transmission=attenuation['transmission'])


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
                                     ensure_ascii=False).encode('utf-8')).hexdigest()


def _scale_source_instrument(source, global_meta, instrument):
    """Reuse optical coefficients at the same wavelength without rewriting history.

    Range-gate power scales with P * pulse_width * radius**2 * throughput.
    Direct-detection SNR also needs the changed photon collection gate; it
    must never retain the original high-power SNR after lowering the laser.
    """
    original = global_meta['instrument_parameters']
    fields = ('laser_peak_power_W', 'pulse_width_s', 'receiver_radius_m', 'optical_efficiency')
    target = {key: float(instrument.get(key, original.get(key, 0))) for key in fields}
    before = {key: float(original.get(key, 0)) for key in fields}
    if any(not math.isfinite(value) or value <= 0 for value in (*before.values(), *target.values())):
        raise ValueError('来源缺少有效仪器元数据，无法换算当前发射功率，请重新计算大气')
    scale = math.prod((target[key] / before[key]) ** (2 if key == 'receiver_radius_m' else 1)
                      for key in fields)
    noise = global_meta.get('noise_model', {})
    gate_before = float(noise.get('gate_time_s', before['pulse_width_s']))
    if not math.isfinite(gate_before) or gate_before <= 0:
        raise ValueError('来源接收门元数据无效，请重新计算大气')
    gate_scale = target['pulse_width_s'] / gate_before
    if not math.isfinite(scale) or scale <= 0 or not math.isfinite(gate_scale) or gate_scale <= 0:
        raise ValueError('来源仪器功率或接收门换算无效，请重新计算大气')
    if not (math.isclose(scale, 1, rel_tol=1e-12) and math.isclose(gate_scale, 1, rel_tol=1e-12)):
        snrs = source.get('curve_snr_db', [])
        if any(snr is not None for snr in snrs):
            if noise.get('model') != 'direct_detection_photoelectron':
                raise ValueError('来源噪声模型不支持功率换算，请重新计算大气')
            background = float(noise['background_power_W'])
            if not math.isfinite(background) or background < 0:
                raise ValueError('来源背景功率无效，请重新计算大气')
            source['curve_snr_db'] = [
                snr + 20 * math.log10(scale) + 10 * math.log10(gate_scale)
                + 10 * math.log10((power + background) / (power * scale + background))
                if snr is not None and power > 0 else None
                for snr, power in zip(snrs, source['curve_power_w'])]
        source['signal_power_w'] *= scale
        source['curve_power_w'] = [power * scale for power in source['curve_power_w']]
    source.update(pulse_width_s=target['pulse_width_s'],
                  instrument_parameters=target, source_instrument_parameters=before,
                  instrument_power_scale=scale)


def read_source(data_dir, summary_path, run_id, scene, distance_m, *, instrument=None):
    if scene not in SCENES:
        raise ValueError('不支持的大气类型')
    distance_m = float(distance_m)
    if not math.isfinite(distance_m) or distance_m <= 0:
        raise ValueError('测量距离必须为有限正数')
    rain = scene in ('light_rain', 'moderate_rain', 'heavy_rain')
    path = Path(data_dir) / ('rain_power.csv' if rain else f'{scene}_power.csv')
    column = f'{scene}_power_signal_raw' if rain else 'power_signal_raw'
    try:
        raw = path.read_bytes()
        reader = csv.DictReader(raw.decode('utf-8-sig').splitlines())
        if column not in (reader.fieldnames or []) or 'range_m' not in reader.fieldnames:
            raise ValueError('来源缺少无噪声功率字段，请重新计算光学结果')
        fields = reader.fieldnames or []
        snr_column = (f'{scene}_snr_db' if rain else 'snr_db')
        rows = list(reader)
        samples = [(float(row['range_m']), float(row[column])) for row in rows]
        curve_snr = []
        for row in rows:
            raw_snr = row.get(snr_column, '')
            try:
                value = float(raw_snr) if raw_snr != '' else None
                curve_snr.append(value if value is not None and math.isfinite(value) else None)
            except (TypeError, ValueError):
                curve_snr.append(None)
        global_meta = json.loads(Path(summary_path).read_text(encoding='utf-8'))['global']
        wavelength = float(global_meta['wavelength_nm']) * 1e-9
        pulse_width = float(global_meta['instrument_parameters']['pulse_width_s'])
    except (OSError, KeyError) as exc:
        raise ValueError(f'来源缺少数据或仪器元数据，请先重算：{exc}') from exc
    if (not samples or any(not math.isfinite(r) or not math.isfinite(p) or r <= 0 or p < 0
                           for r, p in samples)
            or not math.isfinite(wavelength) or wavelength <= 0
            or not math.isfinite(pulse_width) or pulse_width <= 0):
        raise ValueError('来源距离、功率或仪器元数据无效')
    if not min(r for r, _ in samples) <= distance_m <= max(r for r, _ in samples):
        raise ValueError('测量距离超出来源曲线范围')
    actual, power = min(samples, key=lambda pair: abs(pair[0] - distance_m))
    source = dict(run_id=run_id, scene=scene, requested_range_m=distance_m,
                  actual_range_m=actual, signal_power_w=power, wavelength_m=wavelength,
                  pulse_width_s=pulse_width, csv_sha256=hashlib.sha256(raw).hexdigest(),
                  power_column=column, snr_column=snr_column if snr_column in fields else None,
                  curve_range_m=[r for r, _ in samples],
                  curve_power_w=[p for _, p in samples],
                  curve_snr_db=curve_snr if snr_column in fields else [])
    if instrument is not None:
        _scale_source_instrument(source, global_meta, instrument)
    source['digest'] = digest(source)
    return source


def echo_snr_precheck(source):
    """Engineering screen using source echo SNR, not wind spectral SNR.

    Use the same nearest range bin as the source power. Missing SNR does not
    prove a failure: leave those sources to the receiver's existing checks.
    A farthest eligible bin is only an upper envelope for layered scenes;
    the selected bin must independently satisfy the threshold.
    """
    samples = list(zip(source.get('curve_range_m', []), source.get('curve_snr_db', [])))
    eligible = [r for r, snr in samples
                if snr is not None and math.isfinite(snr) and snr >= ECHO_MIN_SNR_DB]
    upper = max(eligible, default=None)
    selected = next((snr for r, snr in samples if r == source['actual_range_m']), None)
    if selected is not None and not math.isfinite(selected):
        selected = None
    check = dict(status='unavailable', snr_db=selected, threshold_db=ECHO_MIN_SNR_DB,
                 max_range_m=upper, reason='回波 SNR 数据缺失，未启用距离预判')
    if source['signal_power_w'] == 0:
        check.update(status='blocked', reason='无法计算：信号光子率为 0，回波 SNR 无有效值')
    elif selected is not None:
        beyond = upper is not None and source.get('requested_range_m', source['actual_range_m']) > upper
        blocked = selected < ECHO_MIN_SNR_DB or beyond
        limit = f'{upper:g} m' if upper is not None else '无达标距离'
        cause = '信号 SNR 过低' if selected < ECHO_MIN_SNR_DB else '距离超过 SNR 动态上限'
        check.update(status='blocked' if blocked else 'passed',
                     reason=(f'无法计算：{cause}；回波 SNR {selected:.2f} dB，'
                             f'门槛 {ECHO_MIN_SNR_DB:.2f} dB；动态距离上限：{limit}'
                             if blocked else '回波 SNR 预判通过'))
    return check


def precheck_result(request):
    """Return an exportable refusal without fabricating detector events."""
    source, settings = request['source'], request['settings']
    check = echo_snr_precheck(source)
    if check['status'] != 'blocked':
        return None
    energy = 6.62607015e-34 * 299792458.0 / source['wavelength_m']
    return dict(algorithm_version=ALGORITHM_VERSION, key=request['key'],
                mode=settings['mode'], source=source, settings=settings,
                summary=dict(valid=False, reason=check['reason'], velocity_m_s=None,
                             snr_db=None, peak_hz=None, error_m_s=None,
                             truth_m_s=settings['velocity_m_s']),
                diagnostics=dict(echo_snr_precheck=check,
                                 source_signal_photon_rate_hz=source['signal_power_w'] / energy),
                histogram=dict(lag_ns=[], counts=[]),
                spectrum=dict(frequency_hz=[], power=[], noise_reference=[]))


def make_request(source, settings):
    mode = settings.get('mode', 'matlab_compat_corrected')
    defaults = mode_defaults(mode)
    unknown = set(settings) - set(defaults) - {'mode', 'local_rate_override_hz'}
    if unknown:
        raise ValueError(f'未知测风参数：{sorted(unknown)}')
    if 'local_rate_override_hz' in settings:
        value = float(settings['local_rate_override_hz'])
        if not math.isfinite(value) or value <= 0:
            raise ValueError('本振光子率必须为有限正数；清空输入可恢复自动匹配')
        settings = {**settings, 'local_rate_override_hz': value}
    request = dict(algorithm_version=ALGORITHM_VERSION, source=source,
                   settings={**defaults, **settings, 'mode': mode})
    # The coherent receive record is exactly one instrument pulse wide.  Keep
    # the derived value in the request so legacy callers cannot decouple it.
    request['settings']['window_ns'] = float(source['pulse_width_s']) * 1e9
    # Legacy manually entered rates never override the physical scene-derived
    # rates in the corrected receiver. Keep them in the schema only for old
    # callers, but normalize them out of the request identity.
    if mode == 'matlab_compat_corrected':
        for key in ('local_rate_hz', 'signal_rate_hz'):
            request['settings'][key] = defaults[key]
    request['key'] = digest(request)
    return request
