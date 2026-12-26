"""Headless NiceGUI container tests (run with the gui Python environment)."""
import copy
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'src')]
try:
    from nicegui import ui
except ModuleNotFoundError:
    raise unittest.SkipTest('UI 测试请使用 gui Python 环境')
import demo_ui as demo
from wind_ui import WindPanel


class WindLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        demo._ui_state.clear()
        cls.wind = WindPanel(ROOT, lambda: (demo._DATA_DIR(), demo._SUMMARY(), None), [], {},
                             instrument=demo._FIXED_INSTRUMENT)
        cls.callbacks = []
        cls.summary = demo.load_summary()
        with ui.column() as cls.container:
            demo.build_left_panel(cls.summary, cls.callbacks, cls.wind)
            demo._build_right_panel_with_refresh(cls.summary, cls.callbacks, cls.wind)
        cls.elements = list(cls.container.descendants())

    def find(self, kind, label):
        return next(e for e in self.elements if isinstance(e, kind)
                    and (getattr(e, 'text', None) == label or e._props.get('label') == label))

    def test_left_switch_preserves_hidden_inputs_and_parameters(self):
        before = copy.deepcopy(demo._collect_overrides())
        ids = {key: control.id for key, control in demo._inputs.items()}
        selector = self.find(ui.select, '其他输入与管理')
        history = self.find(ui.expansion, '历史记录')
        instrument = self.find(ui.expansion, '系统仿真参数')
        self.assertFalse(history.visible)
        selector.value = '历史记录'
        self.assertTrue(history.visible)
        self.assertTrue(instrument.visible)
        selector.value = '雾 — 场景参数'
        self.assertFalse(history.visible)
        self.assertTrue(self.find(ui.expansion, '雾 — 场景参数').visible)
        selector.value = '收起'
        self.assertEqual(before, demo._collect_overrides())
        self.assertEqual(ids, {key: control.id for key, control in demo._inputs.items()})
        for label in ('写入并重算', '查看日志', '计算测风'):
            button = self.find(ui.button, label)
            self.assertTrue(button.visible)
            parent = button.parent_slot.parent
            while parent != self.container:
                self.assertTrue(parent.visible)
                parent = parent.parent_slot.parent

    def test_right_panel_has_three_charts_without_power_curve(self):
        charts = [e for e in self.elements if isinstance(e, ui.echart)]
        self.assertEqual(charts, [self.wind.snr_curve, self.wind.histogram, self.wind.spectrum])
        self.assertFalse(hasattr(self.wind, 'power_curve'))

    def test_removed_controls_keep_fixed_internal_instrument(self):
        for field in ('wavelength_nm', 'laser_peak_power_W', 'pulse_width_s',
                      'receiver_radius_m', 'optical_efficiency'):
            self.assertNotIn(('cli', field), demo._inputs)
        self.assertNotIn('velocity_m_s', self.wind.inputs)
        overrides = demo._collect_overrides()
        self.assertEqual(overrides['instrument']['laser_peak_power_W'], 10)
        self.assertEqual(overrides['instrument']['pulse_width_s'], 1e-6)
        self.assertEqual(overrides['cli']['wavelength-nm'], 1550)
        self.assertAlmostEqual(overrides['cli']['system-constant'], 9.424777960769381)
        self.assertEqual(self.wind.request()['settings']['velocity_m_s'], 10)
        self.assertTrue(self.wind.signal_photons._props['readonly'])
        self.assertIn('建议本振区间', self.wind.local_hint.text)

    def test_photon_hints_have_three_separate_parenthesized_lines(self):
        labels = [self.wind.local_hint, self.wind.match_hint, self.wind.receive_hint]
        self.assertEqual(len({label.id for label in labels}), 3)
        for label, prefix in zip(labels, ('建议本振区间', '匹配值', '接收光衰后信号')):
            self.assertTrue(label.text.startswith(f'（{prefix}：'), label.text)
            self.assertTrue(label.text.endswith('）'), label.text)
            self.assertEqual(label.text.count('（'), 1)
        self.assertEqual(self.wind.local_hint.parent_slot.parent.default_slot.children, labels)

    def test_empty_wind_page_and_independent_parameter_registry(self):
        self.assertIn('尚无测风结果', self.wind.summary.text)
        self.assertEqual(self.wind.spectrum.options['series'], [])
        self.assertEqual(self.wind.histogram.options['series'], [])
        self.assertFalse(set(self.wind.inputs.values()) & set(demo._inputs.values()))
        self.assertEqual(self.callbacks, [])  # Current right panel renders wind only.
        self.assertEqual(self.wind.request()['settings']['mode'], 'matlab_compat_corrected')
        self.assertNotIn('local_rate_hz', self.wind.inputs)
        self.assertNotIn('signal_rate_hz', self.wind.inputs)
        self.assertIn('local_rate_override_hz', self.wind.inputs)

    def test_receiver_mode_is_carried_into_request_and_loads_defaults(self):
        self.assertEqual(self.wind.request()['settings']['mode'], 'matlab_compat_corrected')
        self.assertEqual(self.wind.request()['settings']['pulses'], 200)
        request = self.wind.request()
        self.assertAlmostEqual(request['settings']['window_ns'], request['source']['pulse_width_s'] * 1e9)

    def test_layered_power_chart_has_no_undefined_data_symbol(self):
        chart = demo.fig_layered_power(True)
        self.assertIn('data', chart)
        self.assertIn('layout', chart)


class WindSubprocessTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = ui.column()

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'src').mkdir()
        for name in ('wind_io.py', 'wind_worker.py', 'wind_receiver.py', 'wind_matlab_receiver.py', 'spad_detector.py'):
            shutil.copy2(ROOT / 'src' / name, self.root / 'src' / name)
        self.summary_path = self.root / 'summary.json'
        self.summary_path.write_text(json.dumps({'global': {'wavelength_nm': 1550,
            'instrument_parameters': {'pulse_width_s': 1e-6}}}), encoding='utf-8')
        (self.root / 'maritime_haze_power.csv').write_text('range_m,power_signal_raw\n1000,2e-11\n', encoding='utf-8')
        self.log = []
        with self.host:
            self.wind = WindPanel(self.root, lambda: (self.root, self.summary_path, 'fixture'), self.log, {})
            self.wind.build_inputs()
            self.wind.build_controls()
            self.wind.build_results()
        self.python_patch = patch('wind_ui.resolve_mie_python_executable',
                                  return_value=str(ROOT / '.pixi/envs/mie/python.exe'))
        self.python_patch.start()

    async def asyncTearDown(self):
        self.python_patch.stop()
        self.temp.cleanup()

    async def test_run_render_export_data_and_stale_detection(self):
        await self.wind.run()
        self.assertIsNotNone(self.wind.result, self.log)
        self.assertEqual(self.wind.result['source']['run_id'], 'fixture')
        self.assertEqual(len(self.wind.spectrum.options['series']), 2)
        self.assertEqual(len(self.wind.histogram.options['series']), 1)
        self.assertNotIn('已过期', self.wind.summary.text)
        self.assertIn('cps', self.wind.photon_summary.text)
        self.assertIn(' × 10', self.wind.photon_summary.text)
        self.assertNotIn('e+', self.wind.photon_summary.text)
        self.assertNotIn('cps', self.wind.detail.text)
        self.assertNotIn('独立事件链', self.wind.detail.text)
        self.assertNotIn('默认阈值经仿真标定', self.wind.detail.text)
        self.assertNotIn('光衰：', self.wind.photon_summary.text)
        self.assertIn('峰值负荷', self.wind.detail.text)
        self.assertTrue(self.wind.result['summary']['valid'], self.wind.detail.text)
        self.assertLess(abs(self.wind.result['summary']['error_m_s']), 1)
        self.assertNotIn('风速：', self.wind.summary.text)
        self.assertNotIn('设定速度', self.wind.detail.text)
        self.assertNotIn('误差', self.wind.detail.text)
        self.wind.inputs['local_rate_override_hz'].value = 1e7
        self.assertIn('已过期', self.wind.summary.text)
        self.wind.inputs['local_rate_override_hz'].value = None
        self.assertNotIn('已过期', self.wind.summary.text)
        (self.root / 'maritime_haze_power.csv').write_text('range_m,power_signal_raw\n1000,3e-11\n', encoding='utf-8')
        self.wind.refresh()
        self.assertIn('已过期', self.wind.summary.text)
        self.assertFalse(self.wind.running)
        self.assertIsNone(self.wind.process)

    async def test_old_result_without_rate_diagnostics_still_renders(self):
        await self.wind.run()
        self.assertIsNotNone(self.wind.result, self.log)
        for key in ('local_photon_rate_hz_actual', 'signal_photon_rate_hz_actual',
                    'local_control', 'detector_load_limit'):
            self.wind.result['diagnostics'].pop(key, None)
        self.wind.result['key'] = 'legacy-key'
        self.wind.refresh()
        self.assertIn('光子率摘要不可用', self.wind.photon_summary.text)
        self.assertIn('已过期', self.wind.summary.text)
        self.wind.result['diagnostics']['attenuation'] = {'attenuation_db': 12.345}
        self.wind.refresh()
        self.assertNotIn('光衰：', self.wind.photon_summary.text)
        self.wind.result['diagnostics']['attenuation'] = None
        self.wind.refresh()
        self.assertNotIn('光衰：', self.wind.photon_summary.text)

    async def test_bin_width_ps_roundtrip_and_restore(self):
        self.assertEqual(self.wind.inputs['dt_ns'].value, 500)
        self.assertEqual(self.wind.request()['settings']['dt_ns'], 0.5)
        self.wind.inputs['dt_ns'].value = 250
        self.assertEqual(self.wind.state['settings']['dt_ns'], 0.25)
        self.assertEqual(self.wind.request()['settings']['dt_ns'], 0.25)
        with self.host:
            restored = WindPanel(self.root, self.wind.source_paths, [], self.wind.state)
            restored.build_inputs()
        self.assertEqual(restored.inputs['dt_ns'].value, 250)
        self.wind.inputs['dt_ns'].value = 500
        self.assertEqual(self.wind.settings()['dt_ns'], 0.5)

    async def test_manual_local_photons_rerun_changes_histogram_and_clear_restores(self):
        await self.wind.run()
        automatic = copy.deepcopy(self.wind.result)
        signal, hint = self.wind.signal_photons.value, self.wind.local_hint.text
        self.wind.inputs['local_rate_override_hz'].value = 1e7
        self.assertIn('已过期', self.wind.summary.text)
        self.assertEqual(self.wind.local_hint.text, hint)
        await self.wind.run()
        manual = self.wind.result
        self.assertFalse(manual['diagnostics']['local_rate_auto'])
        self.assertAlmostEqual(manual['diagnostics']['local_photon_rate_hz_actual'], 1e7)
        self.assertNotEqual(automatic['histogram'], manual['histogram'])
        self.assertEqual(signal, self.wind.signal_photons.value)
        self.assertNotIn('已过期', self.wind.summary.text)
        self.assertIn('手动输入', self.wind.detail.text)
        self.wind.inputs['local_rate_override_hz'].value = None
        await self.wind.run()
        self.assertEqual(automatic['key'], self.wind.result['key'])
        self.assertEqual(automatic['histogram'], self.wind.result['histogram'])

    async def test_manual_overload_is_reported_before_spawning_worker(self):
        self.wind.inputs['local_rate_override_hz'].value = 1e15
        with patch('wind_ui.asyncio.create_subprocess_exec') as spawn:
            await self.wind.run()
            spawn.assert_not_called()
        self.assertIn('负荷上限', self.wind.status.text)
        self.assertIsNone(self.wind.result)
        self.assertFalse(self.wind.running)

    async def test_source_change_refreshes_readonly_signal_and_recommendation_without_run(self):
        before = self.wind.signal_photons.value, self.wind.local_hint.text
        (self.root / 'maritime_haze_power.csv').write_text(
            'range_m,power_signal_raw\n500,1e-12\n1000,3e-11\n', encoding='utf-8')
        self.wind.refresh()
        self.assertNotEqual(before[0], self.wind.signal_photons.value)
        self.assertNotEqual(before[1], self.wind.local_hint.text)
        self.wind.distance.value = 500
        self.assertLess(self.wind.signal_photons.value, before[0])
        self.assertIsNone(self.wind.result)

    async def test_old_high_power_result_is_scaled_for_current_instrument(self):
        metadata = json.loads(self.summary_path.read_text(encoding='utf-8'))
        metadata['global']['instrument_parameters'].update(
            laser_peak_power_W=200, pulse_width_s=2e-6,
            receiver_radius_m=.05, optical_efficiency=.8)
        self.summary_path.write_text(json.dumps(metadata), encoding='utf-8')
        self.wind.instrument = dict(demo._FIXED_INSTRUMENT)
        self.wind.refresh()
        request = self.wind.request()
        self.assertAlmostEqual(request['source']['signal_power_w'], 2e-11 / 40)
        self.assertAlmostEqual(request['settings']['window_ns'], 1000)
        await self.wind.run()
        self.assertIsNotNone(self.wind.result, self.log)
        self.assertEqual(self.wind.result['source']['instrument_parameters']['laser_peak_power_W'], 10)
        self.assertEqual(self.wind.result['diagnostics']['attenuation']['transmission'], 1)
        self.assertFalse(self.wind.receive_hint.visible)
        (self.root / 'maritime_haze_power.csv').write_text(
            'range_m,power_signal_raw\n1000,1e-5\n', encoding='utf-8')
        self.wind.refresh()
        self.assertTrue(self.wind.receive_hint.visible)
        self.assertIn('接收光衰后信号', self.wind.receive_hint.text)
        self.wind.distance.value = 2000
        self.assertFalse(self.wind.receive_hint.visible)

    async def test_low_snr_refusal_clears_old_results_and_recovers(self):
        await self.wind.run()
        self.assertTrue(self.wind.spectrum.visible)
        path = self.root / 'maritime_haze_power.csv'
        path.write_text('range_m,power_signal_raw,snr_db\n500,2e-11,20\n1000,1e-15,-40\n')
        with patch('wind_ui.asyncio.create_subprocess_exec') as spawn:
            await self.wind.run()
            spawn.assert_not_called()
        self.assertIn('无法计算', self.wind.summary.text)
        self.assertIn('-40.00 dB', self.wind.summary.text)
        self.assertIn('可测距离上限：500 m', self.wind.summary.text)
        self.assertNotIn('门槛', self.wind.summary.text)
        self.assertNotIn('本振', self.wind.photon_summary.text)
        self.assertIn('信号光子率', self.wind.photon_summary.text)
        self.assertFalse(self.wind.spectrum.visible)
        self.assertFalse(self.wind.histogram.visible)
        self.assertEqual(self.wind.spectrum.options['series'], [])
        self.assertEqual(self.wind.histogram.options['series'], [])
        self.assertTrue(self.wind.snr_curve.visible)
        json.dumps(self.wind.result, allow_nan=False)
        self.assertIs(self.wind.state['result'], self.wind.result)
        self.wind.distance.value = 500
        self.assertIn('已过期', self.wind.summary.text)
        await self.wind.run()
        self.assertTrue(self.wind.spectrum.visible, self.log)
        self.assertTrue(self.wind.histogram.visible, self.log)
        self.assertIn('本振光子率', self.wind.photon_summary.text)
        self.assertNotIn('未计算', self.wind.histogram.options['title']['text'])
        self.assertEqual(len(self.wind.histogram.options['series']), 1)

    async def test_cancel_releases_worker(self):
        task = asyncio.create_task(self.wind.run())
        async with asyncio.timeout(10):
            while self.wind.process is None and not task.done():
                await asyncio.sleep(0.01)
            self.assertIsNotNone(self.wind.process, self.log)
            self.wind.cancel()
            await task
        self.assertIn('已取消', self.wind.status.text)
        self.assertIsNone(self.wind.result)
        self.assertIsNone(self.wind.process)
        self.assertFalse(self.wind.running)


if __name__ == '__main__':
    unittest.main()
