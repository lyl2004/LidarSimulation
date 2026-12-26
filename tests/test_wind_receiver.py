"""Wind physics and file-contract regressions; uses the existing mie environment."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from spad_detector import detect, positive_lag_histogram
from wind_io import (DEFAULTS, MODES, ECHO_MIN_SNR_DB, echo_snr_precheck,
                     make_request, mode_defaults, photon_recommendation,
                     precheck_result, read_source, receive_photon_plan)
from wind_receiver import estimate_spectrum, simulate, validate
from wind_matlab_receiver import attenuate_receive, dynamic_local_rate, matlab_histogram, probability_fft


def source(power=1e-10):
    return dict(wavelength_m=1550e-9, pulse_width_s=1e-6,
                actual_range_m=1000.0, signal_power_w=power)


class DetectorTests(unittest.TestCase):
    def test_poisson_thinning_and_efficiency_once(self):
        events, _ = detect(np.full(200000, 0.4), np.random.default_rng(1),
                           dt_s=1e-9, efficiency=0.3, dead_s=0)
        self.assertAlmostEqual(len(events)/200000, -math.expm1(-0.12), delta=0.002)

    def test_dead_time_is_nonparalyzable_and_boundary_inclusive(self):
        events, _ = detect(np.full(21, 1000), np.random.default_rng(2),
                           dt_s=1e-9, efficiency=1, dead_s=5e-9)
        np.testing.assert_array_equal(events, [0, 5, 10, 15, 20])

    def test_afterpulse_has_no_cascade_and_respects_recovery(self):
        mean = np.zeros(1000)
        mean[0] = 1000
        events, stats = detect(mean, np.random.default_rng(3), dt_s=1e-9,
                               efficiency=1, dead_s=5e-9,
                               afterpulse_probability=1, afterpulse_tau_s=100e-9)
        self.assertEqual(stats['afterpulse_candidates'], 1)
        self.assertLessEqual(len(events), 2)
        self.assertTrue(np.all(np.diff(events) >= 5))
        _, disabled = detect(mean, np.random.default_rng(3), dt_s=1e-9,
                             efficiency=1, dead_s=5e-9)
        self.assertEqual(disabled['afterpulse_candidates'], 0)

    def test_histogram_matches_enumeration_and_empty(self):
        first, second = np.array([0, 2, 5, 9]), np.array([1, 2, 4, 9])
        expected = [sum(a-b == lag for a in first for b in second) for lag in range(5)]
        np.testing.assert_array_equal(positive_lag_histogram(first, second, 4), expected)
        self.assertEqual(positive_lag_histogram(np.array([], dtype=int), second, 4).sum(), 0)


class ReceiverTests(unittest.TestCase):
    def test_manual_local_rate_reaches_both_chains_and_changes_histogram(self):
        src = source(2e-11)
        settings = dict(mode='matlab_compat_corrected', pulses=200, window_ns=1000)
        suggestion = photon_recommendation(src, settings)
        low, high = [simulate(src, {**settings, 'local_rate_override_hz': rate})
                     for rate in (suggestion['lower_rate_hz'], suggestion['upper_rate_hz'])]
        for result, rate in ((low, suggestion['lower_rate_hz']),
                             (high, suggestion['upper_rate_hz'])):
            d = result['diagnostics']
            self.assertFalse(d['local_rate_auto'])
            self.assertAlmostEqual(d['local_photon_rate_hz_actual'], rate)
            self.assertAlmostEqual(d['local_mean_per_bin'], rate * settings.get('dt_ns', .5) * 1e-9)
            self.assertLessEqual(d['local_control']['peak_load'], d['detector_load_limit'])
            self.assertEqual(result['summary']['truth_m_s'], 10)
        self.assertNotEqual(low['histogram']['counts'], high['histogram']['counts'])
        self.assertNotEqual(low['probability_chain']['p'], high['probability_chain']['p'])
        self.assertEqual(low['diagnostics']['signal_photon_rate_hz_actual'],
                         high['diagnostics']['signal_photon_rate_hz_actual'])

    def test_manual_request_identity_and_clear_restore_automatic(self):
        src = source(2e-11)
        settings = dict(mode='matlab_compat_corrected', pulses=32)
        automatic = make_request(src, settings)
        manual = make_request(src, {**settings, 'local_rate_override_hz': 1e7})
        self.assertNotEqual(automatic['key'], manual['key'])
        self.assertNotEqual(manual['key'], make_request(src, {
            **settings, 'local_rate_override_hz': 2e7})['key'])
        self.assertEqual(automatic, make_request(src, settings))
        self.assertTrue(simulate(src, automatic['settings'])['diagnostics']['local_rate_auto'])

    def test_recommendation_spans_match_and_respects_load_after_attenuation(self):
        for power in (1e-13, 2e-11, 1e-8):
            with self.subTest(power=power):
                src = source(power)
                p = mode_defaults('matlab_compat_corrected')
                rec = photon_recommendation(src, p)
                self.assertAlmostEqual(rec['lower_rate_hz'], rec['matched_rate_hz'] * .25)
                self.assertGreaterEqual(rec['upper_rate_hz'], rec['matched_rate_hz'] * .999)
                self.assertLessEqual(rec['upper_rate_hz'], rec['matched_rate_hz'] * 4)
                for rate in (rec['lower_rate_hz'], rec['upper_rate_hz']):
                    _, _, control, _ = receive_photon_plan(src, {**p, 'local_rate_override_hz': rate})
                    self.assertLessEqual(control['peak_load'], control['load_limit'])
                self.assertEqual(rec, photon_recommendation(src, {**p, 'local_rate_override_hz': 1e99}))
                if power == 1e-8:
                    self.assertLess(rec['transmission'], 1)
                    self.assertLess(rec['receive_signal_rate_hz'], rec['source_signal_rate_hz'])

    def test_manual_rate_rejects_invalid_and_overloaded_inputs(self):
        settings = dict(mode='matlab_compat_corrected', pulses=32)
        for rate in (0, -1, float('nan'), float('inf')):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                make_request(source(), {**settings, 'local_rate_override_hz': rate})
        with self.assertRaisesRegex(ValueError, '负荷上限'):
            simulate(source(), {**settings, 'local_rate_override_hz': 1e15})
        self.assertIsNone(photon_recommendation(source(0), settings)['lower_rate_hz'])

    def test_only_corrected_receiver_mode_is_available(self):
        self.assertNotIn('matlab_compat_raw', MODES)
        with self.assertRaises(ValueError):
            simulate(source(), dict(mode='matlab_compat_raw', pulses=32))

    def test_scene_power_and_sample_interval_reach_corrected_detector(self):
        common = dict(mode='matlab_compat_corrected', pulses=32,
                      window_ns=1000, max_lag_ns=100, seed=17,
                      doppler_random_std_m_s=0, doppler_broadening_std_m_s=0)
        dim = simulate(source(1e-12), dict(common, dt_ns=0.5))
        bright = simulate(source(1e-11), dict(common, dt_ns=1.0))
        self.assertNotEqual(dim['diagnostics']['signal_photon_rate_hz_actual'],
                            bright['diagnostics']['signal_photon_rate_hz_actual'])
        self.assertNotEqual(dim['diagnostics']['local_photon_rate_hz_actual'],
                            bright['diagnostics']['local_photon_rate_hz_actual'])
        self.assertEqual(dim['event_chain']['parameters']['dt_s'], 0.5e-9)
        self.assertEqual(bright['event_chain']['parameters']['dt_s'], 1.0e-9)

    def test_automatic_receive_attenuation_bypasses_safe_signal(self):
        p = mode_defaults('matlab_compat_corrected')
        signal = 1e6
        background = 1e3
        attenuated = attenuate_receive(signal, background, p)
        self.assertEqual(attenuated[3]['status'], 'bypass')
        self.assertEqual(attenuated[3]['transmission'], 1)
        p['auto_attenuation'] = 1
        strong = attenuate_receive(1e10, background, p)
        self.assertEqual(strong[3]['status'], 'applied')
        self.assertLess(strong[3]['transmission'], 1)
        self.assertLessEqual(strong[2]['peak_load'], p['detector_load_limit'])

    def test_attenuation_is_inactive_when_disabled(self):
        p = mode_defaults('matlab_compat_corrected')
        p['auto_attenuation'] = 0
        result = attenuate_receive(1e12, 1e3, p)
        self.assertEqual(result[3]['status'], 'bypass')
        self.assertEqual(result[3]['transmission'], 1)

    def test_attenuated_near_range_recovers_and_reports_diagnostics(self):
        result = simulate(source(1e-8), dict(mode='matlab_compat_corrected',
            velocity_m_s=5, seed=31, auto_attenuation=1))
        self.assertTrue(result['diagnostics']['attenuation']['transmission'] < 1)
        self.assertEqual(result['diagnostics']['attenuation']['status'], 'applied')
        self.assertTrue(result['summary']['valid'], result['summary'])
        self.assertLess(abs(result['summary']['error_m_s']), 1)
    def test_auto_local_rate_matches_or_limits_both_recovery_chains(self):
        p = mode_defaults('matlab_compat_corrected')
        for dead, event_dead, dt in ((30, 50, .5), (100, 50, .5), (0, 1, 2)):
            p.update(dead_ns=dead, event_dead_ns=event_dead, dt_ns=dt)
            for signal in (0, 1e4, 1e6, 4e6, 1e8, 1e10):
                with self.subTest(dead=dead, event_dead=event_dead, dt=dt, signal=signal):
                    c = dynamic_local_rate(signal, 1e3, p)
                    self.assertGreaterEqual(c['local_photon_rate_hz'], 0)
                    self.assertLessEqual(c['local_photon_rate_hz'], c['target_local_rate_hz'])
                    if c['overloaded']:
                        self.assertEqual(c['local_photon_rate_hz'], 0)
                    else:
                        self.assertLessEqual(c['peak_load'], p['detector_load_limit'] + 1e-14)
                    if not c['limited'] and signal:
                        self.assertEqual(c['local_photon_rate_hz'], signal + 1e3)

    def test_auto_rates_ignore_legacy_inputs_and_truth(self):
        p = mode_defaults('matlab_compat_corrected')
        a = dynamic_local_rate(1e6, 100, p)
        p.update(velocity_m_s=90, seed=1)
        self.assertEqual(a, dynamic_local_rate(1e6, 100, p))
        settings = dict(mode='matlab_compat_corrected')
        self.assertEqual(make_request(source(), settings)['key'], make_request(
            source(), dict(settings, local_rate_hz=123, signal_rate_hz=456))['key'])

    def test_calibrated_limit_requires_local_oscillator_headroom(self):
        p = mode_defaults('matlab_compat_corrected')
        signal = (p['detector_load_limit'] * .99 / 50e-9 - p['dark_hz']) / p['efficiency']
        control = dynamic_local_rate(signal, 0, p)
        self.assertTrue(control['overloaded'])
        self.assertEqual(control['local_photon_rate_hz'], 0)

    def test_calibrated_defaults_recover_without_lowering_background(self):
        for velocity, seed in ((-20, 41), (0, 53), (20, 67)):
            result = simulate(source(2e-11), dict(mode='matlab_compat_corrected',
                              velocity_m_s=velocity, seed=seed))
            self.assertTrue(result['summary']['valid'], result['summary'])
            self.assertLess(abs(result['summary']['error_m_s']), 1)

    def test_zero_velocity_is_anchored_to_reference_carrier(self):
        result = simulate(source(2e-11), dict(mode='matlab_compat_corrected',
                          velocity_m_s=0, seed=53))
        self.assertTrue(result['summary']['valid'], result['summary'])
        self.assertEqual(result['summary']['peak_hz'], 80e6)
        self.assertEqual(result['summary']['velocity_m_s'], 0.0)

    def test_unified_zero_velocity_does_not_interpolate_off_reference_bin(self):
        result = simulate(source(), dict(velocity_m_s=0, seed=1, pulses=300,
                                         dead_ns=0, afterpulse_probability=0,
                                         max_lag_ns=100))
        self.assertTrue(result['summary']['valid'], result['summary'])
        self.assertEqual(result['summary']['peak_hz'], 80e6)
        self.assertEqual(result['summary']['velocity_m_s'], 0.0)

    def test_auto_rate_zero_signal_and_overload_are_invalid(self):
        settings = dict(mode='matlab_compat_corrected', pulses=32,
                        window_ns=1000, max_lag_ns=100, auto_attenuation=0)
        for power in (0, 1e-9):
            result = simulate(source(power), settings)
            self.assertFalse(result['summary']['valid'])
            self.assertIsNone(result['summary']['velocity_m_s'])
            self.assertEqual(result['diagnostics']['local_photon_rate_hz_actual'], 0)
            self.assertEqual(result['diagnostics']['signal_photon_rate_hz_actual'],
                             power / result['diagnostics']['photon_energy_j'])
            json.dumps(result, allow_nan=False)
        for power in (-1, float('nan')):
            with self.assertRaises(ValueError):
                simulate(source(power), settings)

    def test_mode_defaults_follow_corrected_statistics_requirements(self):
        self.assertEqual(mode_defaults('matlab_compat_corrected')['window_ns'], 5000.0)
        self.assertEqual(mode_defaults('matlab_compat_corrected')['pulses'], 200)
        with self.assertRaises(ValueError):
            simulate(source(), dict(mode='matlab_compat_corrected', pulses=1))

    def test_attenuation_limits_dark_events_and_zero_signal(self):
        p = mode_defaults('matlab_compat_corrected')
        p['attenuation_max_db'] = 0
        _, _, _, a = attenuate_receive(1e10, 1e3, p)
        self.assertEqual(a['status'], 'range_limit')
        self.assertEqual(a['transmission'], 1)
        p['dark_hz'] = 1e9
        _, _, _, a = attenuate_receive(1e10, 1e3, p)
        self.assertEqual(a['status'], 'unrecoverable')
        result = simulate(source(0), dict(mode='matlab_compat_corrected', pulses=32))
        self.assertFalse(result['summary']['valid'])
        result = simulate(source(1e-9), dict(mode='matlab_compat_corrected',
                          pulses=32, attenuation_max_db=0))
        self.assertFalse(result['summary']['valid'])
        self.assertIn('光衰能力不足', result['summary']['reason'])

    def test_attenuation_preserves_source_and_dark_rate(self):
        src = source(1e-8)
        result = simulate(src, dict(mode='matlab_compat_corrected', pulses=32, seed=41))
        a = result['diagnostics']['attenuation']
        self.assertEqual(src['signal_power_w'], 1e-8)
        self.assertEqual(result['source'], src)
        self.assertAlmostEqual(a['signal_photon_rate_hz'] / a['raw_signal_photon_rate_hz'], a['transmission'])
        self.assertAlmostEqual(a['background_photon_rate_hz'] / a['raw_background_photon_rate_hz'], a['transmission'])
        self.assertAlmostEqual(result['diagnostics']['local_control']['peak_load'], 6.4)
        self.assertEqual(result['settings']['dark_hz'], mode_defaults('matlab_compat_corrected')['dark_hz'])

    def test_attenuation_bypass_does_not_change_either_chain(self):
        settings = dict(mode='matlab_compat_corrected', pulses=32, seed=41)
        a = simulate(source(2e-11), settings)
        b = simulate(source(2e-11), dict(settings, auto_attenuation=0))
        self.assertEqual(a['diagnostics']['attenuation']['transmission'], 1)
        for key in ('summary', 'spectrum', 'histogram', 'probability_chain', 'event_chain'):
            self.assertEqual(a[key], b[key])

    def test_corrected_mode_uses_scene_power_and_independent_event_chain(self):
        compat = simulate(source(), dict(mode='matlab_compat_corrected', pulses=32,
                                         window_ns=1000, max_lag_ns=100))
        self.assertEqual(compat['mode'], 'matlab_compat_corrected')
        self.assertTrue(compat['event_chain']['independent_of_fft'])
        self.assertTrue(compat['diagnostics']['source_power_used'])
        self.assertEqual(len(compat['probability_chain']['p']), 2000)
    def test_corrected_noise_floor_uses_scene_power(self):
        settings = dict(mode='matlab_compat_corrected', pulses=32,
                        window_ns=1000, max_lag_ns=100, seed=17)
        dim = simulate(source(1e-11), settings)
        bright = simulate(source(1e-9), settings)
        self.assertTrue(dim['diagnostics']['source_power_used'])
        self.assertTrue(bright['diagnostics']['source_power_used'])
        self.assertNotEqual(dim['summary']['noise_power_per_bin'],
                            bright['summary']['noise_power_per_bin'])

    def test_doppler_random_offsets_and_gaussian_broadening_are_applied(self):
        settings = dict(mode='matlab_compat_corrected', pulses=32,
                        window_ns=1000, max_lag_ns=100, seed=17,
                        doppler_random_std_m_s=1.0,
                        doppler_broadening_std_m_s=2.0)
        result = simulate(source(), settings)
        self.assertGreater(result['diagnostics']['doppler_offset_std_hz'], 0)
        power = np.asarray(result['spectrum']['power'])
        peak = int(np.argmax(power))
        half_max_bins = np.count_nonzero(power >= power[peak] * 0.5)
        self.assertGreater(half_max_bins, 1)

    def test_corrected_gate_does_not_scale_with_dark_prf_tail(self):
        result = simulate(source(1e-13), dict(mode='matlab_compat_corrected', pulses=200,
                                         max_lag_ns=100, background_power_w=1e-15))
        self.assertEqual(result['settings']['pulses'], 200)
        self.assertLess(result['diagnostics']['effective_window_ns'],
                        result['event_chain']['period_s'] * 1e9)
        self.assertLess(result['diagnostics']['effective_noise_amp'],
                        result['settings']['noise_amp'])
        self.assertTrue(result['summary']['valid'], result['summary'])

    def test_matlab_arrays_and_histogram_boundaries(self):
        out = probability_fft(0.1, 0.1, dt_s=1e-9, duration_s=32e-9,
                              dead_s=0, beat_hz=1e6, noise_amp=0,
                              rng=np.random.default_rng(1))
        self.assertEqual(len(out['q']), 32)
        self.assertEqual(len(out['frequency_hz']), 32)  # 2N-1 is odd; MATLAB endpoint
        np.testing.assert_array_equal(matlab_histogram(np.array([2e-9]),
            np.array([0, 1e-9, 2e-9]), np.array([-1e-9, 0, 1e-9, 2e-9])), [0, 1, 2])
    def test_known_signed_velocities_and_repeatability(self):
        for velocity in (-8, 0, 8):
            with self.subTest(velocity=velocity):
                settings = dict(velocity_m_s=velocity, pulses=300, dead_ns=0,
                                afterpulse_probability=0, max_lag_ns=100)
                result = simulate(source(), settings)
                self.assertTrue(result['summary']['valid'], result['summary'])
                self.assertAlmostEqual(result['summary']['velocity_m_s'], velocity, delta=0.8)
        a = simulate(source(), dict(pulses=30, max_lag_ns=100))
        b = simulate(source(), dict(pulses=30, max_lag_ns=100))
        self.assertEqual(a['summary'], b['summary'])
        self.assertEqual(a['spectrum'], b['spectrum'])
        self.assertEqual(a['histogram'], b['histogram'])

    def test_no_signal_false_positives_with_coloured_detector_noise(self):
        for seed in range(8):
            with self.subTest(seed=seed):
                result = simulate(source(0), dict(pulses=300, seed=seed, max_lag_ns=100))
                self.assertFalse(result['summary']['valid'], result['summary'])
                self.assertIsNone(result['summary']['velocity_m_s'])

    def test_no_events_is_invalid_and_json_safe(self):
        result = simulate(source(0), dict(pulses=5, lo_power_w=0, background_power_w=0, dark_hz=0))
        self.assertFalse(result['summary']['valid'])
        self.assertEqual(sum(result['histogram']['counts']), 0)
        json.dumps(result, allow_nan=False)

    def test_snr_power_definition_and_truth_independent_estimator(self):
        frequency = np.arange(101) * 2e6
        power = np.ones(101)
        power[39:42] += [3, 6, 3]
        settings = {**DEFAULTS, 'search_min_mhz': 20, 'search_max_mhz': 180}
        result = estimate_spectrum(frequency, power, settings, 1550e-9, 1000)
        self.assertTrue(result['valid'])
        self.assertAlmostEqual(result['snr_db'], 10*math.log10(4))
        settings['velocity_m_s'] = 999999
        self.assertEqual(result, estimate_spectrum(frequency, power, settings, 1550e-9, 1000))

    def test_odd_even_frequency_axis_and_energy_split(self):
        even = simulate(source(), dict(pulses=100, dead_ns=0, split=0.2, max_lag_ns=100))
        odd = simulate(source(), dict(pulses=2, window_ns=199.5))
        self.assertEqual(len(even['spectrum']['frequency_hz']), 201)
        self.assertEqual(len(odd['spectrum']['frequency_hz']), 200)
        one, two = even['diagnostics']['channels']
        self.assertLess(one['events'], two['events'])
        self.assertLess(odd['spectrum']['frequency_hz'][-1], 1e9)

    def test_invalid_windows_aliasing_prf_and_resource_limits(self):
        for settings in (dict(window_ns=5000), dict(dt_ns=10), dict(prf_hz=200000),
                         dict(pulses=20001), dict(pulses=1.1), dict(split=1),
                         dict(velocity_m_s=1000), dict(lo_power_w=float('nan'))):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                validate(source(), settings)


class SourceContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.summary = self.folder / 'summary.json'
        self.summary.write_text(json.dumps({'global': {'wavelength_nm': 1550,
            'instrument_parameters': {'pulse_width_s': 1e-6}}}), encoding='utf-8')
        (self.folder / 'rain_power.csv').write_text(
            'range_m,light_rain_power_signal_raw,light_rain_power_observed_raw\n100,1e-10,999\n200,2e-11,999\n', encoding='utf-8')

    def tearDown(self):
        self.temp.cleanup()

    def read(self):
        return read_source(self.folder, self.summary, 'test-run', 'light_rain', 110)

    def test_power_change_rescales_echo_snr_gate_and_identity_without_rewriting_source(self):
        instrument = dict(laser_peak_power_W=200, pulse_width_s=2e-6,
                          receiver_radius_m=.05, optical_efficiency=.8)
        noise = dict(model='direct_detection_photoelectron', background_power_W=1e-12,
                     quantum_efficiency=.6, average_pulses=1000, gate_time_s=2e-6)
        self.summary.write_text(json.dumps({'global': dict(wavelength_nm=1550,
            instrument_parameters=instrument, noise_model=noise)}), encoding='utf-8')

        def physical_snr(power, gate):
            energy = 6.62607015e-34 * 3e8 / 1550e-9
            signal_e = power * .6 * gate / energy
            background_e = 1e-12 * .6 * gate / energy
            return 20 * math.log10(signal_e / math.sqrt((signal_e + background_e) / 1000))

        path = self.folder / 'rain_power.csv'
        path.write_text('range_m,light_rain_power_signal_raw,light_rain_snr_db\n'
                        f'100,1e-10,{physical_snr(1e-10, 2e-6)}\n'
                        f'200,2e-11,{physical_snr(2e-11, 2e-6)}\n', encoding='utf-8')
        before_csv, before_summary = path.read_bytes(), self.summary.read_bytes()
        target = {**instrument, 'laser_peak_power_W': 1, 'pulse_width_s': 1e-6}
        scaled = read_source(self.folder, self.summary, 'test-run', 'light_rain', 110, instrument=target)
        self.assertAlmostEqual(scaled['signal_power_w'], 1e-10 / 400)
        self.assertEqual(scaled['curve_power_w'], [1e-10 / 400, 2e-11 / 400])
        self.assertEqual(scaled['pulse_width_s'], 1e-6)
        self.assertAlmostEqual(scaled['curve_snr_db'][0], physical_snr(1e-10 / 400, 1e-6))
        self.assertAlmostEqual(scaled['curve_snr_db'][1], physical_snr(2e-11 / 400, 1e-6))
        self.assertEqual(scaled['source_instrument_parameters']['laser_peak_power_W'], 200)
        other = read_source(self.folder, self.summary, 'test-run', 'light_rain', 110,
                            instrument={**target, 'laser_peak_power_W': 2})
        self.assertNotEqual(make_request(scaled, {})['key'], make_request(other, {})['key'])
        self.assertNotEqual(make_request(scaled, {})['key'], make_request(self.read(), {})['key'])
        self.assertEqual(path.read_bytes(), before_csv)
        self.assertEqual(self.summary.read_bytes(), before_summary)

    def test_power_scaling_refuses_missing_instrument_metadata(self):
        with self.assertRaisesRegex(ValueError, '仪器元数据'):
            read_source(self.folder, self.summary, 'test-run', 'light_rain', 110,
                        instrument={'laser_peak_power_W': 1})

    def test_raw_power_mapping_and_digest_invalidation(self):
        s = self.read()
        self.assertEqual(s['signal_power_w'], 1e-10)
        self.assertEqual(s['actual_range_m'], 100)
        old = make_request(s, {})['key']
        self.assertNotEqual(old, make_request(s, dict(seed=1))['key'])
        path = self.folder / 'rain_power.csv'
        path.write_text(path.read_text().replace('1e-10', '2e-10'))
        self.assertNotEqual(old, make_request(self.read(), {})['key'])

    def test_echo_snr_upper_envelope_and_local_dips(self):
        src = dict(source(), curve_range_m=[100, 200, 300, 400],
                   curve_snr_db=[20, -5, ECHO_MIN_SNR_DB, -30])
        for distance, status in ((100, 'passed'), (200, 'blocked'),
                                 (300, 'passed'), (400, 'blocked')):
            src.update(actual_range_m=distance, requested_range_m=distance)
            check = echo_snr_precheck(src)
            self.assertEqual(check['status'], status)
            self.assertEqual(check['max_range_m'], 300)
        src['curve_snr_db'] = [-10] * 4
        self.assertIsNone(echo_snr_precheck(src)['max_range_m'])
        result = precheck_result(make_request(src, {}))
        self.assertFalse(result['summary']['valid'])
        self.assertEqual(result['histogram']['counts'], [])
        self.assertNotIn('local_photon_rate_hz_actual', result['diagnostics'])
        json.dumps(result, allow_nan=False)

    def test_missing_and_nonfinite_snr_are_json_safe_not_false_failures(self):
        path = self.folder / 'rain_power.csv'
        path.write_text('range_m,light_rain_power_signal_raw,light_rain_snr_db\n'
                        '100,1e-10,nan\n200,2e-11,inf\n300,1e-12,-inf\n')
        src = self.read()
        self.assertEqual(src['curve_snr_db'], [None, None, None])
        self.assertEqual(echo_snr_precheck(src)['status'], 'unavailable')
        self.assertIsNone(precheck_result(make_request(src, {})))
        src['signal_power_w'] = 0
        self.assertIsNotNone(precheck_result(make_request(src, {})))

    def test_worker_rejects_low_echo_snr_before_receiver(self):
        src = self.read()
        src['curve_snr_db'] = [-40, -50]
        request = make_request(src, {})
        request_path, output = self.folder / 'request.json', self.folder / 'result.json'
        request_path.write_text(json.dumps(request), encoding='utf-8')
        completed = subprocess.run([sys.executable, str(ROOT / 'src/wind_worker.py'),
                                    '--request', str(request_path), '--output', str(output)],
                                   capture_output=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        result = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(result, precheck_result(request))

    def test_missing_metadata_and_out_of_range_are_not_silently_replaced(self):
        with self.assertRaises(ValueError):
            read_source(self.folder, self.summary, 'test', 'light_rain', 201)
        self.summary.write_text('{}')
        with self.assertRaises(ValueError):
            self.read()

    def test_worker_roundtrip_preserves_source(self):
        request = make_request(self.read(), dict(pulses=32))
        request_path, output = self.folder / 'request.json', self.folder / 'result.json'
        request_path.write_text(json.dumps(request), encoding='utf-8')
        completed = subprocess.run([sys.executable, str(ROOT / 'src/wind_worker.py'),
                                    '--request', str(request_path), '--output', str(output)],
                                   capture_output=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stdout)
        result = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(result['key'], request['key'])
        self.assertEqual(result['source'], request['source'])
        self.assertFalse(output.with_suffix('.tmp').exists())


if __name__ == '__main__':
    unittest.main()
