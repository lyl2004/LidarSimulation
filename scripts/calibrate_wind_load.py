"""Offline probability-chain screening; verify the selected limit with full runs.

Truth is used only to score calibration trials, never by the LO controller.
Run with the mie Python; writes a compact JSON report to --output.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from wind_io import SCENES, mode_defaults
from wind_matlab_receiver import C, H, _summary, dynamic_local_rate, probability_fft
from wind_receiver import simulate


def screen(limit, baseline, velocity, seed):
    p = mode_defaults('matlab_compat_corrected')
    p.update(detector_load_limit=limit, velocity_m_s=velocity, seed=seed)
    energy = H * C / (p['wavelength_nm'] * 1e-9)
    background = p['background_power_w'] / energy
    signal = max(0, (baseline / (50e-9) - p['dark_hz']) / p['efficiency'] - background)
    control = dynamic_local_rate(signal, background, p)
    if control['overloaded']:
        return dict(valid=False, overloaded=True, error=None)
    dt = p['dt_ns'] * 1e-9
    local = control['local_photon_rate_hz']
    noise = p['noise_amp'] * (local + signal + background) * dt / np.sqrt(p['pulses'])
    wavelength = p['wavelength_nm'] * 1e-9
    arrays = probability_fft(local * dt, signal * dt, dt_s=dt,
        duration_s=p['window_ns'] * 1e-9, dead_s=p['dead_ns'] * 1e-9,
        beat_hz=p['reference_mhz'] * 1e6 + 2 * velocity / wavelength,
        noise_amp=noise, rng=np.random.default_rng(np.random.SeedSequence(seed).spawn(5)[0]),
        background=background * dt, efficiency=p['efficiency'], visibility=p['visibility'],
        corrected=True, broadening_std_hz=p['doppler_broadening_std_m_s'] * 2 / wavelength)
    # Screening assumes events exist; full receiver runs must verify this.
    summary = _summary(arrays, p, wavelength, 1, signal * dt, p['visibility'], noise)
    return dict(valid=summary['valid'], overloaded=False,
                error=summary['error_m_s'], baseline=baseline, velocity=velocity, seed=seed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--verify', action='store_true', help='Run full receiver on bundled scene powers')
    parser.add_argument('--fine', action='store_true', help='Validate selected limit with independent seeds')
    args = parser.parse_args()
    if args.verify:
        rows = []
        root = ROOT / 'temp/lidar_1d/default_result'
        meta = json.loads((root / 'summary.json').read_text(encoding='utf-8'))['global']
        for scene in SCENES:
            rain = scene in ('light_rain', 'moderate_rain', 'heavy_rain')
            path = root / 'data' / ('rain_power.csv' if rain else scene + '_power.csv')
            column = scene + '_power_signal_raw' if rain else 'power_signal_raw'
            with path.open(encoding='utf-8-sig') as handle:
                samples = [(float(r['range_m']), float(r[column])) for r in csv.DictReader(handle)]
            for distance in (500, 1000, 3000):
                actual, power = min(samples, key=lambda r: abs(r[0] - distance))
                source = dict(signal_power_w=power, actual_range_m=actual,
                    wavelength_m=meta['wavelength_nm'] * 1e-9,
                    pulse_width_s=meta['instrument_parameters']['pulse_width_s'])
                for velocity in (-20, 0, 20):
                    for seed in (101, 211):
                        result = simulate(source, dict(mode='matlab_compat_corrected',
                            velocity_m_s=velocity, seed=seed))
                        s = result['summary']
                        rows.append(dict(scene=scene, distance_m=actual, signal_power_w=power,
                            velocity=velocity, seed=seed, valid=s['valid'], error=s['error_m_s'],
                            reason=s['reason'], control=result['diagnostics']['local_control']))
            subset = [r for r in rows if r['scene'] == scene]
            print(json.dumps(dict(scene=scene, trials=len(subset), valid=sum(r['valid'] for r in subset),
                wrong=sum(r['valid'] and abs(r['error']) > 1 for r in subset))), flush=True)
        report = dict(method='full probability and event chains; default settings; holdout seeds 101/211',
            limit=mode_defaults('matlab_compat_corrected')['detector_load_limit'], rows=rows)
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        return
    if args.fine:
        limit = mode_defaults('matlab_compat_corrected')['detector_load_limit']
        rows = [screen(limit, b, v, seed)
                for b in (.14, .2, .5, 1, 2, 4, 6, 7.2, 7.5, 7.59, 7.6, 7.92)
                for v in (-40, -20, -5, 0, 5, 20, 50, 80) for seed in (41, 53, 67)]
        valid = [r for r in rows if r['valid']]
        report = dict(method='selected limit, headroom guard enabled, holdout velocities/seeds',
            limit=limit, trials=len(rows), valid=len(valid),
            wrong=sum(abs(r['error']) > 1 for r in valid),
            max_error=max(abs(r['error']) for r in valid), rows=rows)
        print(json.dumps({k: v for k, v in report.items() if k != 'rows'}), flush=True)
        Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
        return
    reports = []
    for limit in (.25, .5, 1, 2, 4, 8, 16, 32, 64, 128):
        rows = [screen(limit, b, v, seed)
                for b in sorted(set([.14, .2, .5, 1, 2, 4, 8, 16, 32, 64, .95 * limit]))
                for v in (-20, 0, 20, 50) for seed in (17, 29)]
        eligible = [r for r in rows if not r['overloaded']]
        valid = [r for r in eligible if r['valid']]
        wrong = [r for r in valid if abs(r['error']) > 1]
        report = dict(limit=limit, eligible=len(eligible), valid=len(valid),
                      wrong=len(wrong), max_error=max([abs(r['error']) for r in valid], default=None),
                      failures=[r for r in eligible if not r['valid'] or abs(r['error']) > 1])
        reports.append(report)
        print(json.dumps({k: v for k, v in report.items() if k != 'failures'}), flush=True)
    Path(args.output).write_text(json.dumps(dict(
        method='probability-chain screening, 1 m/s error tolerance, default receiver timing/background',
        reports=reports), indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
