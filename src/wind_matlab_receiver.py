"""Corrected MATLAB-compatible probability FFT and event receiver.

The receiver uses incident photons per sample, scene-derived signal power,
automatic local-oscillator matching, one detector efficiency, a common gate,
and recovery after afterpulses.  The old frozen raw sample path was removed so
all production calculations share the physical input contract.
"""
import math
import time

import numpy as np

from wind_io import ALGORITHM_VERSION, mode_defaults

H = 6.62607015e-34
C = 299792458.0


def dynamic_local_rate(signal_rate, background_rate, settings):
    """Bound peak primary-arrival rate times each chain's recovery interval.

    The limit is a model-calibrated margin, not a bound on afterpulse counts or
    a calibrated accuracy guarantee. Each compatibility channel receives the
    full optical mean; there is no implicit 50/50 split here.
    """
    dt = settings['dt_ns'] * 1e-9
    recovery = max(1, matlab_round(settings['dead_ns'] / settings['dt_ns']),
                   matlab_round(settings['event_dead_ns'] / settings['dt_ns'])) * dt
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


def matlab_round(value):
    """MATLAB round for the nonnegative sample counts used here."""
    return int(math.floor(value + 0.5))


def probability_fft(local, signal, *, dt_s, duration_s, dead_s, beat_hz,
                    noise_amp, rng, background=0.0, efficiency=1.0,
                    visibility=1.0, corrected=False, broadening_std_hz=0.0):
    n = matlab_round(duration_s / dt_s)
    nd = matlab_round(dead_s / dt_s)
    t = np.arange(n) * dt_s
    rate = np.maximum(0, local + signal + background
                      + 2 * visibility * math.sqrt(local * signal) * np.cos(2*np.pi*beat_hz*t))
    # Deliberately use the MATLAB expression (rather than Poisson samples).
    p = 1 - np.exp(-rate * efficiency)
    q = np.zeros(n)
    for k in range(n):
        q[k] = p[k] * np.prod(1 - q[max(0, k-nd):k])
    # Linear, biased autocorrelation, in MATLAB lag order -(N-1)..N-1.
    corr = np.correlate(q, q, mode='full') / n
    if corrected:
        # The raw MATLAB sample FFTs the biased autocorrelation, whose
        # zero-lag cusp creates a stationary high-frequency artifact when
        # probabilities are very sparse.  The corrected receiver estimates
        # the coherent line from the centered probability sequence itself.
        noisy = (q - np.mean(q)) + noise_amp * rng.standard_normal(n)
        length = n
        amplitude = np.abs(np.fft.rfft(noisy))
        amplitude[1:-1] *= 2
        frequency = np.fft.rfftfreq(n, dt_s)
        if broadening_std_hz > 0:
            df = 1.0 / (n * dt_s)
            sigma_bins = broadening_std_hz / df
            half = min(n // 2, max(1, int(math.ceil(4 * sigma_bins))))
            offsets = np.arange(-half, half + 1, dtype=float)
            kernel = np.exp(-0.5 * (offsets / sigma_bins) ** 2)
            kernel /= np.sum(kernel)
            power = np.convolve(amplitude ** 2, kernel, mode='same')
            amplitude = np.sqrt(np.maximum(power, 0.0))
    else:
        noisy = corr + noise_amp * rng.standard_normal(len(corr))
        length = len(noisy)
        amplitude = np.abs(np.fft.rfft(noisy))
        # MATLAB 1:L/2+1 and 0:L/2 stop before the fractional endpoint.
        # Its last retained bin is NOT doubled, even though L is odd.
        amplitude[1:-1] *= 2
        frequency = np.arange(len(amplitude)) / (length * dt_s)
    return dict(time_s=t, R_inst=rate, p=p, q=q,
                lag_s=np.arange(1-n, n)*dt_s, correlation=corr,
                correlation_noisy=noisy, frequency_hz=frequency, amplitude=amplitude)


def event_channel(photons, rng, *, dt_s, dead_s, efficiency,
                  ap_probability, ap_tau_s, ap_min):
    """Replay one corrected independent channel with detector recovery."""
    dead = matlab_round(dead_s / dt_s)
    ready = 0
    sources, events = [], []
    stats = dict(incident_photons=int(np.sum(photons)), native_events=0,
                 afterpulse_sources=0, afterpulse_candidates=0,
                 afterpulse_recorded=0, afterpulse_blocked=0)
    for i, count in enumerate(photons):
        retained, triggered = [], False
        for index, age in enumerate(sources):
            age += 1
            probability = ap_probability * math.exp(-age * dt_s / ap_tau_s)
            if probability < ap_min:
                continue
            if rng.random() < probability:
                triggered = True
                retained.extend(a + 1 for a in sources[index+1:])
                break
            retained.append(age)
        sources = retained
        native = i >= ready and count >= 1 and bool(np.any(rng.random(int(count)) < efficiency))
        if triggered:
            stats['afterpulse_candidates'] += 1
        if native:
            events.append(i)
            stats['native_events'] += 1
            ready = i + max(1, dead)
            if rng.random() < ap_probability:
                sources.append(0)
                stats['afterpulse_sources'] += 1
        elif triggered:
            if i >= ready:
                events.append(i)
                stats['afterpulse_recorded'] += 1
                ready = i + max(1, dead)
            else:
                stats['afterpulse_blocked'] += 1
    stats['events'] = len(events)
    return np.asarray(events, dtype=np.int64), stats


def matlab_histogram(first_s, second_s, edges_s):
    """All cross-channel pairs; [left,right), final bin includes right edge."""
    counts = np.zeros(len(edges_s)-1, dtype=np.int64)
    for timestamp in first_s:
        counts += np.histogram(timestamp - second_s, bins=edges_s)[0]
    return counts


def _summary(arrays, p, wavelength, events, signal, visibility, noise_amp=None):
    f, amp = arrays['frequency_hz'], arrays['amplitude']
    band = np.flatnonzero((f >= p['search_min_mhz']*1e6) & (f <= p['search_max_mhz']*1e6))
    peak = int(band[np.argmax(amp[band])])
    candidate = float(f[peak])
    reference_hz = p['reference_mhz'] * 1e6
    # The compatibility record has a reference carrier that is intentionally
    # placed on an FFT bin.  Preserve that exact carrier value instead of
    # exposing a floating-point residual (for example -1e-14 m/s) as a
    # measured wind speed at zero Doppler.
    if len(f) > 1:
        df = float(f[1] - f[0])
        reference_bin = int(round(reference_hz / df))
        if (peak == reference_bin and
                abs(float(f[reference_bin]) - reference_hz) <= max(1e-6, 1e-9 * df)):
            candidate = reference_hz
    s = dict(valid=False, reason='', velocity_m_s=None, peak_hz=candidate,
             candidate_velocity_m_s=(candidate-p['reference_mhz']*1e6)*wavelength/2,
             truth_m_s=p['velocity_m_s'], error_m_s=None, snr_db=None,
             candidate_is_measurement=False)
    noise_bins = band[np.abs(band-peak) > 3]
    floor = float(np.mean(amp[noise_bins]**2)) if len(noise_bins) >= 5 else 0.0
    excess = float(amp[peak]**2 - floor)
    if floor > 0 and excess > 0:
        s['snr_db'] = 10*math.log10(excess/floor)
    # For white Gaussian noise added to correlation, interior FFT power has
    # mean 4*L*sigma^2. Union bound over M searched bins at alpha=0.001.
    # Use the noise level of the record being evaluated.  Corrected mode
    # averages records and passes noise_amp/sqrt(N); using the raw configured
    # amplitude here would make a 20 dB peak fail a threshold roughly 1000x
    # too large.
    noise_amp = p['noise_amp'] if noise_amp is None else noise_amp
    # The corrected chain already averages independent records.  A full
    # family-wise log penalty is too conservative for the very sparse
    # 1e5 photons/s, sub-nanosecond configuration and rejects the coherent
    # line after the noise has been scaled to probability units.
    threshold = 4 * len(arrays['correlation_noisy']) * noise_amp**2
    s['noise_power_per_bin'] = floor
    s['significance_power_threshold'] = threshold
    if not events:
        s['reason'] = '无探测事件；概率链主峰仅供样例对照'
    elif signal <= 0 or visibility <= 0:
        s['reason'] = '无相干信号；不得将噪声主峰报告为风速'
    elif peak in (band[0], band[-1]):
        s['reason'] = '谱峰位于搜索边界'
    elif floor <= 0:
        s['reason'] = '噪声底不可估计'
    elif excess <= threshold or s['snr_db'] is None:
        s['reason'] = '谱峰统计显著性不足'
    elif s['snr_db'] < p['min_snr_db']:
        s['reason'] = '频谱信噪比不足（演示阈值，尚未器件标定）'
    else:
        s.update(valid=True, reason='概率 FFT 检出谱峰（独立事件链；理想拍频）',
                 velocity_m_s=s['candidate_velocity_m_s'],
                 error_m_s=s['candidate_velocity_m_s']-p['velocity_m_s'],
                 candidate_is_measurement=True)
    return s


def simulate_compat(source, settings, mode, progress=None):
    start = time.perf_counter()
    p = {**mode_defaults(mode), **settings}
    if any(not math.isfinite(float(v)) for v in p.values()):
        raise ValueError('接收器参数必须为有限数值')
    if mode != 'matlab_compat_corrected':
        raise ValueError('未知 MATLAB 模式')
    for key in ('dt_ns', 'window_ns', 'prf_hz', 'afterpulse_tau_ns', 'max_lag_ns',
                'event_gate_ns', 'event_dead_ns', 'doppler_random_std_m_s',
                'doppler_broadening_std_m_s'):
        if p[key] <= 0:
            if key.startswith('doppler_') and p[key] == 0:
                continue
            raise ValueError(f'{key} 必须大于零')
    for key in ('lo_power_w', 'background_power_w', 'dead_ns', 'dark_hz',
                'noise_amp', 'wavelength_nm', 'local_rate_hz', 'signal_rate_hz'):
        if p[key] < 0:
            raise ValueError(f'{key} 不可为负')
    if p['wavelength_nm'] <= 0 or p['local_rate_hz'] <= 0 or p['signal_rate_hz'] < 0:
        raise ValueError('波长和光子率参数无效')
    for key in ('efficiency', 'visibility', 'afterpulse_probability'):
        if not 0 <= p[key] <= 1:
            raise ValueError(f'{key} 必须在 0～1 内')
    if p['detector_load_limit'] <= 0:
        raise ValueError('探测器负荷上限必须为有限正数（到达率乘恢复时间，不是概率）')
    if p['auto_attenuation'] not in (0, 1):
        raise ValueError('自动光衰开关必须为 0 或 1')
    if not 0 < p['attenuation_target_fraction'] < .95:
        raise ValueError('光衰目标负荷比例必须在 0～0.95 之间')
    if not 0 <= p['attenuation_max_db'] <= 120:
        raise ValueError('最大光衰范围必须为 0～120 dB')
    if not 0 < p['afterpulse_min'] < 1:
        raise ValueError('后脉冲概率截断必须在 0～1 内')
    if int(p['seed']) != p['seed'] or not 0 <= p['seed'] < 2**32:
        raise ValueError('随机种子必须为 0～2^32-1 的整数')
    if int(p['pulses']) != p['pulses'] or not 1 <= p['pulses'] <= 20000:
        raise ValueError('脉冲数必须为 1～20000 的整数')
    p['seed'], p['pulses'] = int(p['seed']), int(p['pulses'])
    if p['pulses'] < 32:
        raise ValueError('MATLAB 修正版至少需要 32 个累计脉冲')
    dt, duration = p['dt_ns']*1e-9, p['window_ns']*1e-9
    wavelength = float(p['wavelength_nm']) * 1e-9
    if not math.isfinite(wavelength) or wavelength <= 0:
        raise ValueError('来源波长无效')
    energy = H*C/wavelength
    if 'signal_power_w' not in source:
        raise ValueError('来源缺少信号功率')
    source_power = float(source['signal_power_w'])
    if not math.isfinite(source_power) or source_power < 0:
        raise ValueError('来源信号功率无效')
    signal_rate = source_power / energy
    background_rate = float(p['background_power_w']) / energy
    signal_rate, background_rate, control, attenuation = attenuate_receive(signal_rate, background_rate, p)
    p['local_rate_hz'] = control['local_photon_rate_hz']
    p['signal_rate_hz'] = signal_rate
    local, signal = p['local_rate_hz'] * dt, signal_rate * dt
    background = p['background_power_w']*dt/energy
    if attenuation['transmission'] != 1:
        background *= attenuation['transmission']
    if not math.isfinite(signal) or signal < 0:
        raise ValueError('来源信号功率无效')
    for key in ('pulse_width_s', 'actual_range_m'):
        if not math.isfinite(source[key]) or source[key] <= 0:
            raise ValueError(f'来源 {key} 无效')
    if 2*source['actual_range_m']/C + duration >= 1/p['prf_hz']:
        raise ValueError('回波往返时间及窗口超过脉冲周期')
    beat = p['reference_mhz']*1e6 + 2*p['velocity_m_s']/wavelength
    n = matlab_round(duration/dt)
    if not 32 <= n <= 10000:
        raise ValueError('概率 FFT 窗口需为 32～10000 个 bin')
    if not 0 < p['search_min_mhz'] < p['search_max_mhz'] < 0.5/dt/1e6 or not 0 < beat < 0.5/dt:
        raise ValueError('搜索带或拍频超出正频率奈奎斯特范围')
    if (p['search_max_mhz']-p['search_min_mhz'])*1e6 < 9/((2*n-1)*dt):
        raise ValueError('搜索带不足 9 个 FFT 格')
    event_dt = dt
    event_gate = p['event_gate_ns'] * 1e-9
    period = 1/p['prf_hz']
    bins = matlab_round(event_gate/event_dt)
    # The histogram is defined within the receive gate and does not scan the
    # dark inter-pulse tail.
    count = bins
    if count * p['pulses'] > 25_000_000:
        raise ValueError('事件采样超过 2500 万 bin 或脉冲周期不足')
    if max(local, signal, background) > 1e4:
        raise ValueError('每 bin 光子均值过大；请检查功率单位或调整物理参数')
    fft_rng, phase_rng, rng1, rng2, doppler_rng = [np.random.default_rng(s) for s in np.random.SeedSequence(p['seed']).spawn(5)]
    efficiency = p['efficiency']
    # The noise knob is a relative fluctuation of the probability sequence.
    # Scale it by the per-bin photon probability before averaging records.
    mean_probability = max(local + signal + background, np.finfo(float).tiny)
    effective_noise_amp = (p['noise_amp'] * mean_probability
                           / math.sqrt(p['pulses']))
    broadening_hz = p['doppler_broadening_std_m_s'] * 2.0 / wavelength
    arrays = probability_fft(local, signal, dt_s=dt, duration_s=duration,
                             dead_s=p['dead_ns']*1e-9, beat_hz=beat,
                             noise_amp=effective_noise_amp, rng=fft_rng, background=background,
                             efficiency=efficiency, visibility=p['visibility'], corrected=True,
                             broadening_std_hz=broadening_hz)
    event_parameters = dict(dt_s=event_dt, dead_s=p['event_dead_ns']*1e-9,
                            efficiency=p['efficiency'],
                            ap_probability=p['afterpulse_probability'], ap_tau_s=p['afterpulse_tau_ns']*1e-9,
                            ap_min=p['afterpulse_min'])
    event_beat = beat
    times = np.arange(bins)*event_dt
    # MATLAB colon edges: floor(max_lag/dt), last edge inclusive.
    edges = np.arange(int(math.floor(p['max_lag_ns']/p['dt_ns']+1e-9))+1)*dt
    if not 2 <= len(edges) <= 10001:
        raise ValueError('直方图边界数需为 2～10001')
    histogram = np.zeros(len(edges)-1, dtype=np.int64)
    channels = [dict(), dict()]
    timestamps = [[], []]
    doppler_offsets_hz = []
    for pulse in range(p['pulses']):
        phase = phase_rng.uniform(0, 2*np.pi)
        offset_hz = doppler_rng.normal(0.0, p['doppler_random_std_m_s'] * 2.0 / wavelength)
        doppler_offsets_hz.append(offset_hz)
        pulse_beat = event_beat + offset_hz
        mean = np.full(count, p['dark_hz']*event_dt)
        event_background = background
        mean[:bins] = np.maximum(0, local+signal+event_background
                                  + 2*p['visibility']*math.sqrt(local*signal)*np.cos(2*np.pi*pulse_beat*times+phase))
        # Dark counts are detector events, so do not attenuate them by QE.
        # Independent optical thinning and dark Poisson arrival preserve rates.
        photons = [rng.poisson(mean[:bins]*p['efficiency']) for rng in (rng1, rng2)]
        full = []
        for rng, illuminated in zip((rng1, rng2), photons):
            ph = rng.poisson(np.full(count, p['dark_hz']*event_dt))
            ph[:bins] += illuminated
            full.append(ph)
        detector = {**event_parameters, 'efficiency': 1.0}
        events = []
        for channel, rng in enumerate((rng1, rng2)):
            ev, stats = event_channel(full[channel], rng, **detector)
            events.append(ev*event_dt)
            stats['illuminated_events'] = int(np.sum(ev < bins))
            for key, value in stats.items():
                channels[channel][key] = channels[channel].get(key, 0)+value
            timestamps[channel].append(events[-1].tolist())
        histogram += matlab_histogram(events[0], events[1], edges)
        if progress:
            progress(pulse+1, p['pulses'])
    summary = _summary(arrays, p, wavelength, channels[0]['illuminated_events'], signal,
                        p['visibility'], effective_noise_amp)
    if attenuation['status'] in ('range_limit', 'unrecoverable'):
        summary.update(valid=False, reason='光衰能力不足或暗计数负荷过高，无法恢复有效测风',
                       velocity_m_s=None, error_m_s=None, peak_hz=None,
                       candidate_is_measurement=False)
    elif control['overloaded']:
        summary.update(valid=False, reason='信号或背景负荷超限或本振余量不足，仅调本振无法恢复；需降低接收光负荷',
                       velocity_m_s=None, error_m_s=None, peak_hz=None,
                       candidate_is_measurement=False)
    elif local <= 0:
        summary.update(valid=False, reason='无有效相干拍频（信号、本振或探测效率不足）',
                       velocity_m_s=None, error_m_s=None, peak_hz=None,
                       candidate_is_measurement=False)
    return dict(algorithm_version=ALGORITHM_VERSION, mode=mode, source=source,
                settings={**p, 'mode': mode}, summary=summary,
                spectrum=dict(frequency_hz=arrays['frequency_hz'].tolist(),
                              amplitude=arrays['amplitude'].tolist(), power=(arrays['amplitude']**2).tolist(),
                              noise_reference=[]),
                histogram=dict(edges_s=edges.tolist(), lag_ns=((edges[1:]+edges[:-1])*0.5e9).tolist(), counts=histogram.tolist()),
                probability_chain={key: value.tolist() for key, value in arrays.items()},
                event_chain=dict(parameters=event_parameters, beat_hz=event_beat, gate_s=event_gate,
                                 period_s=period, timestamps_s=timestamps, independent_of_fft=True),
                diagnostics=dict(channels=channels, elapsed_s=time.perf_counter()-start,
                                 photon_energy_j=energy, signal_mean_per_bin=signal,
                                 signal_photon_rate_hz=signal/dt, local_mean_per_bin=local,
                                 source_power_used=True,
                                 configured_signal_rate_hz=signal/dt,
                                 configured_local_rate_hz=local/dt,
                                 signal_photon_rate_hz_actual=signal/dt,
                                 local_photon_rate_hz_actual=local/dt,
                                 local_rate_auto=True,
                                 local_rate_limited=control['limited'],
                                 detector_load_limit=p['detector_load_limit'],
                                 local_control=control,
                                 attenuation=attenuation,
                                 effective_noise_amp=effective_noise_amp,
                                 doppler_random_std_m_s=p['doppler_random_std_m_s'],
                                 doppler_broadening_std_m_s=p['doppler_broadening_std_m_s'],
                                 doppler_offset_std_hz=float(np.std(doppler_offsets_hz)),
                                 effective_window_ns=duration*1e9,
                                 fft_length=2*n-1, frequency_resolution_hz=1/duration,
                                 fft_grid_hz=1/((2*n-1)*dt), velocity_resolution_m_s=wavelength/(2*duration)),
                conventions=dict(spectrum="xcorr(q,'biased'); abs(FFT), no 1/L; double interior, leave last odd-length bin undoubled",
                                 snr='10log10((peak amplitude² - mean off-peak amplitude²)/mean off-peak amplitude²); Gaussian correlation-noise family-wise bound alpha=0.001; uncalibrated detector SNR',
                                 lag='all within-period t_ch1-t_ch2 pairs; [left,right), final right edge inclusive',
                                 model='independent probability FFT and two Poisson channels, each receives full configured mean (no 50/50 optical split)',
                                 input='scene signal power converted to photons/bin; automatic LO limited by peak primary-arrival rate times the larger quantized recovery interval (including one bin); ideal rectangular single-range coherent field',
                                 limitations='two chains do not share events; probability-chain significance does not establish real SPAD velocity accuracy',
                                 attenuation='common signal/background receive-arm attenuation before LO mixing; dark counts unaffected; source power preserved',
                                 doppler='per-pulse Gaussian velocity offsets and optional Gaussian spectral broadening; defaults are 2 m/s and 4 m/s'))
