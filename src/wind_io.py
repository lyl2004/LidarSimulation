"""Standard-library-only bridge; safe to import in the GUI environment."""
import csv
import hashlib
import json
import math
from pathlib import Path

# Include the echo-SNR precheck policy in cached request identities.
ALGORITHM_VERSION = 'wind-receiver-11'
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
        values.update(COMPAT_DEFAULTS, reference_mhz=80.0, velocity_m_s=0.0,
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


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
                                     ensure_ascii=False).encode('utf-8')).hexdigest()


def read_source(data_dir, summary_path, run_id, scene, distance_m):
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
    unknown = set(settings) - set(defaults) - {'mode'}
    if unknown:
        raise ValueError(f'未知测风参数：{sorted(unknown)}')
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
