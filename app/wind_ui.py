"""Wind UI: stdlib plus NiceGUI; numerical work stays in a hidden subprocess."""
import asyncio
import csv
from functools import partial
import io
import json
import os
import re
import subprocess
import uuid

from nicegui import ui

from path_resolver import resolve_mie_python_executable
from wind_io import (SCENES, echo_snr_precheck, make_request,
                     mode_defaults, photon_recommendation, precheck_result,
                     read_source, receive_photon_plan)

RECEIVER_MODE = 'matlab_compat_corrected'
EDITABLE_INSTRUMENT_KEYS = (
    'dt_ns',
    'dead_ns',
)


class WindPanel:
    def __init__(self, root, source_paths, log, state, *, instrument=None, data_root=None):
        self.root, self.source_paths, self.log, self.state = root, source_paths, log, state
        self.data_root = data_root
        self.instrument = dict(instrument) if instrument is not None else None
        self.inputs = {}
        self.process = None
        self.running = False
        self.cancelled = False
        self.result = state.get('result')
        self.status = None
        self.client = ui.context.client
        self.client.on_delete(self.cancel)

    def build_inputs(self, embedded: bool = False):
        ui.add_css('''
            .wind-input-font .q-field__native,
            .wind-input-font .q-field__input {
                font-family: Roboto, -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif;
                font-size: 14px;
                font-weight: 400;
            }
            .wind-input-font input::placeholder {
                font-family: inherit;
                font-size: inherit;
                font-weight: inherit;
            }
        ''')
        def render():
            self.scene = ui.select(SCENES, value=self.state.get('scene', 'maritime_haze'), label='大气类型 Atmosphere').props('dense outlined options-dense').classes('w-full text-sm wind-input-font')
            self.distance = self._number(
                '测量距离 R (m)', self.state.get('distance', 1000), min=0,
                tooltip='雷达至大气采样位置的距离，单位为米；采用最近距离门的回波。')
            self.signal_photons = self._number(
                '信号光子率 (cps)', None,
                tooltip='所选距离处、接收光衰前的平均回波光子率；1 cps 表示每秒 1 个光子，此值只读。',
            ).props('readonly')
            self.inputs['local_rate_override_hz'] = self._number(
                '本振光子率 (cps)', self.state.get('settings', {}).get('local_rate_override_hz'), min=0,
                tooltip='与回波混合产生拍频的本振光平均光子率，单位为光子/秒；留空时自动匹配。',
            ).classes(add='wind-input-font', remove='font-mono').props('clearable placeholder="留空自动匹配"')
            with ui.column().classes('w-full gap-0'):
                self.local_hint = ui.label('').classes('text-xs text-gray-500 w-full').style('overflow-wrap:anywhere')
                self.match_hint = ui.label('').classes('text-xs text-gray-500 w-full').style('overflow-wrap:anywhere')
                self.receive_hint = ui.label('').classes('text-xs text-gray-500 w-full').style('overflow-wrap:anywhere')
            labels = {
                'dt_ns': 'bin宽度 (ps)',
                'dead_ns': '死时间 τd (ns)',
            }
            tooltips = {
                'dt_ns': '光子事件采样及时间差直方图的分箱宽度；数值越小，时间分箱越细。1 ps = 10⁻¹² 秒。',
                'dead_ns': '探测器触发后的不可响应时长，单位为纳秒（ns）；此期间无法记录新的触发。',
            }
            values = {**mode_defaults(RECEIVER_MODE), **self.state.get('settings', {})}
            for key in EDITABLE_INSTRUMENT_KEYS:
                display_value = values[key] * 1000.0 if key == 'dt_ns' and values[key] is not None else values[key]
                self.inputs[key] = self._number(labels[key], display_value, tooltip=tooltips[key])
            for control in [self.scene, self.distance, *self.inputs.values()]:
                control.on_value_change(self.changed)
            self.refresh_photon_inputs()
        if embedded:
            render()
        else:
            with ui.expansion('系统仿真参数', icon='air', value=True).classes('w-full'):
                render()

    @staticmethod
    def _number(label, value, *, tooltip, **kwargs):
        with ui.row().classes('items-center gap-1 w-full flex-nowrap'):
            ui.label(label).classes('text-sm text-gray-500 shrink-0').style('width:112px; overflow-wrap:anywhere')
            fmt = '%.10g'
            inp = ui.number(value=value, format=fmt, **kwargs).props(
                'dense outlined hide-bottom-space').classes('text-sm font-mono flex-1 min-w-0').tooltip(tooltip)
            return inp

    def build_controls(self):
        with ui.row().classes('gap-2 flex-wrap'):
            self.run_button = ui.button(
                '计算测风', on_click=self.run, icon='air',
                color='rgb(112, 71, 197)',
            ).props('dense unelevated').style('color: white;')
        self.status = ui.label('测风尚未运行').classes('text-xs text-gray-600')

    def settings(self):
        values = {key: control.value for key, control in self.inputs.items()
                  if key != 'local_rate_override_hz' or control.value is not None}
        if values.get('dt_ns') is not None:
            values['dt_ns'] = float(values['dt_ns']) / 1000.0
        return {**values,
                'velocity_m_s': 10.0,
                'mode': RECEIVER_MODE}

    def request(self):
        source = self.read_current_source()
        settings = self.settings()
        return make_request(source, settings)

    def read_current_source(self):
        data, summary, run_id = self.source_paths()
        return read_source(data, summary, run_id, self.scene.value, self.distance.value,
                           instrument=self.instrument)

    def changed(self, _event=None):
        self.state.update(scene=self.scene.value, distance=self.distance.value, settings=self.settings())
        self.refresh()

    def refresh_photon_inputs(self):
        if not hasattr(self, 'local_hint'):
            return
        try:
            source = self.read_current_source()
            preview = photon_recommendation(source, self.settings())
            self.signal_photons.value = preview['source_signal_rate_hz']
            lower, upper = preview['lower_rate_hz'], preview['upper_rate_hz']
            if lower is None:
                self.local_hint.text = '（建议本振区间：当前接收条件下不可用）'
            else:
                self.local_hint.text = (
                    f"（建议本振区间：{self._format_display(lower)}～{self._format_display(upper)} cps）")
            self.match_hint.text = f"（匹配值：{self._format_photon_rate(preview['matched_rate_hz'])}）"
            self.receive_hint.text = (
                f"（接收光衰后信号：{self._format_photon_rate(preview['receive_signal_rate_hz'])}）")
            self.receive_hint.set_visibility(preview['transmission'] < 1)
            check = echo_snr_precheck(source)
            if check['status'] == 'blocked':
                self.local_hint.text = self.local_hint.text[:-1] + '；回波 SNR 预判未通过）'
        except (ValueError, TypeError, KeyError, OSError, OverflowError) as exc:
            self.signal_photons.value = None
            self.local_hint.text = f'（建议区间暂不可用：{exc}）'
            self.match_hint.text = '（匹配值：暂不可用）'
            self.receive_hint.text = '（接收光衰后信号：暂不可用）'
            self.receive_hint.set_visibility(False)

    def build_results(self, *, show_export=True):
        with ui.column().classes('w-full bg-white rounded-lg shadow-sm mt-2 p-5 gap-4 border border-purple-100'):
            ui.label('双通道光子探测').classes('text-lg font-semibold')
            self.summary = ui.label('尚无测风结果：选定来源、距离与参数后，点击左侧“计算测风”。').classes('text-sm text-gray-600')
            self.photon_summary = ui.label('').classes('text-sm text-gray-600')
            self.photon_summary.set_visibility(False)
            with ui.row().classes('w-full items-center gap-3 flex-wrap'):
                ui.label('滚轮缩放 / 拖动底部滑块查看区间 / 单击图例切换曲线').classes('text-xs text-gray-400 italic')
            self.snr_curve = ui.echart(self._chart_options(
                '回波SNR曲线', '距离 R (m)', 'SNR (dB)')).classes('w-full').style('height:420px')
            self.histogram = ui.echart(self._chart_options(
                '双通道事件时间差直方图', 't₁ − t₂ (ns)', '事件对数')).classes('w-full').style('height:420px')
            self.spectrum = ui.echart(self._chart_options(
                '相关函数 FFT 频谱', '频率 (MHz)', '单边谱功率', legend=True)).classes('w-full').style('height:420px')
            with ui.expansion('数值摘要', icon='table_chart', value=True).classes('w-full'):
                self.detail = ui.label('计算完成后显示结果摘要。').classes('text-xs text-gray-600 whitespace-pre-wrap')
            if show_export:
                with ui.row().classes('gap-2 items-center'):
                    ui.label('下载：').classes('text-sm text-gray-400')
                    self.build_export_button()
        if not show_export:
            self.build_csv_export()
        self.refresh()

    def build_export_button(self):
        self.export = ui.button(
            '导出测风结果 JSON', icon='download', on_click=self.download,
            color='rgb(112, 71, 197)',
        ).props('dense unelevated').style('color: white;')

    def build_csv_export(self):
        self.csv_exports = {}
        charts = (
            ('echo_snr', '回波 SNR 曲线', self.snr_curve, ('距离 (m)', '回波 SNR (dB)')),
            ('event_time_difference_histogram', '双通道事件时间差直方图', self.histogram,
             ('事件时间差 (ns)', '事件对数')),
            ('correlation_fft_spectrum', '相关函数 FFT 频谱', self.spectrum,
             ('频率 (MHz)', '事件谱功率', '无拍频探测器噪声参考功率')),
        )
        with ui.row().classes(
            'w-full items-center flex-wrap gap-3 rounded-lg border border-purple-100 bg-white px-5 py-3'
        ):
            ui.label('测风数据导出').classes('font-semibold')
            for key, label, chart, columns in charts:
                button = ui.button(
                    label, icon='download', on_click=partial(self.download_chart_csv, key, columns),
                ).props('dense outline')
                button.disable()
                self.csv_exports[key] = (button, chart)

    def download_chart_csv(self, key, columns):
        button, chart = self.csv_exports[key]
        if not button.enabled or self.result is None:
            return
        series = [dict(item['data']) for item in chart.options['series']]
        coordinates = sorted(set().union(*series))
        buffer = io.StringIO(newline='')
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for x in coordinates:
            writer.writerow((x, *(values.get(x) for values in series)))
        source = self.result['source']
        run_id = re.sub(r'[^A-Za-z0-9_-]', '_', source.get('run_id') or 'local')
        name = f"wind_{source['scene']}_{source['actual_range_m']:g}m_{run_id}_{key}.csv"
        ui.download.content(buffer.getvalue().encode('utf-8-sig'), name, 'text/csv')

    def _refresh_exports(self, ready):
        if hasattr(self, 'csv_exports'):
            for button, chart in self.csv_exports.values():
                has_data = any(series.get('data') for series in chart.options['series'])
                button.set_enabled(ready and has_data)
        else:
            self.export.set_enabled(ready)

    @staticmethod
    def _format_display(value, digits=4):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return str(value)
        if value == 0:
            return '0'
        if 1e-3 <= abs(value) <= 1e4:
            return f'{value:.{digits}g}'
        mantissa, exponent = f'{value:.{digits - 1}e}'.split('e')
        superscript = str(int(exponent)).translate(str.maketrans(
            '-0123456789', '⁻⁰¹²³⁴⁵⁶⁷⁸⁹'))
        return f'{mantissa} × 10{superscript}'

    @staticmethod
    def _chart_options(title, x_label, y_label, *, legend=False):
        options = {
            'title': {'text': title, 'left': 'center', 'textStyle': {'fontSize': 16, 'fontWeight': 'normal', 'color': '#392b4d'}},
            'textStyle': {'fontFamily': 'Arial, sans-serif', 'fontSize': 12, 'color': '#655d70'},
            'color': ['#7042bd', '#8f76ad'],
            'backgroundColor': '#ffffff',
            # 固定绘图区边距，避免功率轴的科学计数法刻度较宽时，
            # ECharts 因 containLabel 自动挤压绘图区，导致与其他图错位。
            'grid': {'left': 105, 'right': 35, 'top': 85, 'bottom': 85, 'containLabel': False},
            'xAxis': {'type': 'value', 'name': x_label, 'nameLocation': 'middle', 'nameGap': 30,
                      'axisLabel': {'color': '#71697a'}, 'nameTextStyle': {'color': '#655d70'},
                      'axisLine': {'lineStyle': {'color': '#d8d0e2'}},
                      'splitLine': {'lineStyle': {'color': '#eee9f3'}}},
            'yAxis': {'type': 'value', 'name': y_label,
                      'axisLabel': {'color': '#71697a'}, 'nameTextStyle': {'color': '#655d70'},
                      'axisLine': {'lineStyle': {'color': '#d8d0e2'}},
                      'splitLine': {'lineStyle': {'color': '#e8e2ef'}}},
            'tooltip': {'trigger': 'axis'},
            'dataZoom': [{'type': 'inside'}, {'type': 'slider', 'bottom': 10, 'height': 20}],
            'series': [],
        }
        if legend:
            options['legend'] = {'top': 32, 'type': 'scroll'}
        return options

    def refresh(self):
        self.refresh_photon_inputs()
        if not hasattr(self, 'summary'):
            return
        result = self.result
        if result is None:
            self.photon_summary.set_visibility(False)
            self._refresh_exports(False)
            return
        try:
            stale = self.request()['key'] != result['key']
        except (ValueError, TypeError):
            stale = True
        s = result['summary']
        snr = f"{self._format_display(s['snr_db'])} dB" if s['snr_db'] is not None else '不可估计'
        self.summary.text = f"{'【已过期，请重算】 ' if stale else ''}测风频谱 SNR：{snr}"
        src, p = result['source'], result['settings']
        scene_label = SCENES[src['scene']]
        self.snr_curve.options['title']['text'] = f'{scene_label}回波SNR曲线'
        d = result.get('diagnostics', {})
        lo = d.get('local_photon_rate_hz_actual')
        sig = d.get('signal_photon_rate_hz_actual')
        control = d.get('local_control') or {}
        rates = (f"本振光子率：{self._format_photon_rate(lo)}　|　信号光子率：{self._format_photon_rate(sig)}"
                 if lo is not None and sig is not None else '光子率摘要不可用')
        blocked = not s['valid'] and (d.get('echo_snr_precheck') or {}).get('status') == 'blocked'
        if blocked:
            sig = d['source_signal_photon_rate_hz']
            self.photon_summary.text = f"信号光子率：{self._format_photon_rate(sig)}"
        else:
            self.photon_summary.text = rates
        self.photon_summary.set_visibility(True)
        load_text = (f"峰值负荷 {self._format_display(control['peak_load'])} / 上限 {self._format_display(control['load_limit'])}；"
                     f"调制深度 {control['modulation_depth']:.1%}\n"
                     if control else '')
        self.detail.text = (f"{self._result_reason(s)}\n"
                            f"来源：{src['run_id'] or '当前结果'} / {SCENES[src['scene']]}；取样距离 {src['actual_range_m']:g} m；"
                            f"无噪声功率 {src['signal_power_w']:.4g} W\n{load_text}"
                            f"本振模式：{'自动匹配' if d.get('local_rate_auto', True) else '手动输入'}\n"
                            f"单脉冲频率尺度 {self._format_display(d.get('frequency_resolution_hz', 0)/1e6)} MHz")
        if blocked:
            check = d['echo_snr_precheck']
            self.summary.text = f"{'【已过期，请重算】 ' if stale else ''}{self._precheck_reason(check)}"
            self.detail.text = (f"来源：{src['run_id'] or '当前结果'} / {scene_label}；取样距离 {src['actual_range_m']:g} m\n"
                                f"无噪声功率 {src['signal_power_w']:.4g} W；信号光子率按来源功率计算\n"
                                '未启动测风计算，事件直方图未生成。')
        check = d.get('echo_snr_precheck') or echo_snr_precheck(src)
        if not blocked:
            limit = check['max_range_m']
            self.detail.text += (f"\n回波 SNR 可测距离上限 {limit:g} m（工程预判）" if limit is not None
                                 else f"\n{check['reason']}")
        curve_x = src.get('curve_range_m', [])
        curve_snr = src.get('curve_snr_db', [])
        if curve_snr and any(v is not None for v in curve_snr):
            self.snr_curve.options.update(series=[{
                'type': 'line', 'showSymbol': False, 'name': SCENES[src['scene']],
                'data': [[x, y] for x, y in zip(curve_x, curve_snr)]
            }])
            limits = [{'yAxis': check['threshold_db'], 'name': '最低回波 SNR'}]
            if check['max_range_m'] is not None:
                limits.append({'xAxis': check['max_range_m'], 'name': '可测距离上限'})
            self.snr_curve.options['series'][0]['markLine'] = {'symbol': 'none', 'data': limits}
        else:
            self.snr_curve.options.update(series=[])
        self.histogram.set_visibility(not blocked)
        self.spectrum.set_visibility(not blocked)
        marks = [{'xAxis': p['reference_mhz'], 'name': '参考频率'}]
        if s['peak_hz'] is not None:
            marks.append({'xAxis': s['peak_hz']/1e6, 'name': '检出峰'})
        if blocked:
            self.histogram.options['title']['text'] = '双通道事件时间差直方图（未计算）'
            self.histogram.options.update(series=[])
            self.spectrum.options['title']['text'] = '相关函数 FFT 频谱（未计算）'
            self.spectrum.options.update(series=[])
        else:
            self.histogram.options['title']['text'] = '双通道事件时间差直方图'
            self.spectrum.options['title']['text'] = '相关函数 FFT 频谱'
            self.spectrum.options.update(
                series=[{'type': 'line', 'showSymbol': False,
                         'data': [[f/1e6, power] for f, power in zip(result['spectrum']['frequency_hz'], result['spectrum']['power'])],
                         'name': '事件谱', 'markLine': {'symbol': 'none', 'data': marks}},
                        {'type': 'line', 'showSymbol': False, 'name': '无拍频探测器噪声参考',
                         'lineStyle': {'type': 'dashed'},
                         'data': [[f/1e6, power] for f, power in zip(result['spectrum']['frequency_hz'], result['spectrum']['noise_reference'])]}],
                legend={'top': 32, 'type': 'scroll'})
            self.histogram.options.update(
                series=[{'type': 'bar', 'data': list(map(list, zip(result['histogram']['lag_ns'], result['histogram']['counts'])))}])
        self.spectrum.update()
        self.snr_curve.update()
        self.histogram.update()
        self._refresh_exports(self.data_root is None or not stale)

    @staticmethod
    def _precheck_reason(check):
        reason = str(check.get('reason', '无法计算'))
        threshold = check.get('threshold_db')
        if threshold is not None:
            reason = reason.replace(f'，门槛 {float(threshold):.2f} dB', '')
        return re.sub('动态距离上限', '可测距离上限', reason)

    @staticmethod
    def _format_photon_rate(value):
        if value == 0:
            return '0 cps'
        mantissa, exponent = f'{value:.3e}'.split('e')
        superscript = str(int(exponent)).translate(str.maketrans('-0123456789', '⁻⁰¹²³⁴⁵⁶⁷⁸⁹'))
        return f'{mantissa} × 10{superscript} cps'

    @staticmethod
    def _result_reason(summary):
        return (summary['reason'].replace('（理想单距离模型）', '')
                .replace('（需超过 6 倍标准误差）', '')
                .replace('（独立事件链；理想拍频）', ''))

    def download(self):
        if self.result:
            data = json.dumps(self.result, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')
            ui.download.content(data, 'wind_result.json', 'application/json')

    def cancel(self, *_args):
        self.cancelled = True
        if self.process is not None and self.process.returncode is None:
            self.process.terminate()

    async def run(self):
        if self.running:
            return
        self.running, self.cancelled = True, False
        self.run_button.disable()
        try:
            request = self.request()
            refused = precheck_result(request)
            if refused is not None:
                self.result = refused
                self.state['result'] = refused
                self.status.text = refused['summary']['reason']
                self.refresh()
                return
            receive_photon_plan(request['source'], request['settings'])
            folder = (self.data_root or self.root) / 'temp/lidar_1d/wind_results' / request['key']
            folder.mkdir(parents=True, exist_ok=True)
            # Unique request/output files also isolate two browser clients.
            token = uuid.uuid4().hex
            request_path, output = folder / f'{token}.request.json', folder / f'{token}.result.json'
            request_path.write_text(json.dumps(request, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            self.status.text = '测风运行中…'
            self.log.append(f"\n[wind] 来源 {request['source']['run_id']}；任务 {request['key']}\n")
            wind_python = resolve_mie_python_executable()
            self.log.append(f'[wind] Python: {wind_python}\n')
            self.process = await asyncio.create_subprocess_exec(
                wind_python, '-u', str(self.root / 'src/wind_worker.py'),
                '--request', str(request_path), '--output', str(output), cwd=str(self.root),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if self.cancelled:
                self.cancel()
            while line := await self.process.stdout.readline():
                message = line.decode('utf-8', errors='replace')
                self.log.append('[wind] ' + message)
                self.status.text = message.strip()
            code = await self.process.wait()
            if self.cancelled:
                self.status.text = '测风已取消；保留此前结果'
            elif code:
                raise RuntimeError('测风计算失败，请查看日志中的具体原因')
            else:
                self.result = json.loads(output.read_text(encoding='utf-8'))
                self.state['result'] = self.result
                self.status.text = '测风完成：' + self._result_reason(self.result['summary'])
                self.refresh()
        except Exception as exc:
            self.log.append(f'[wind] {exc}\n')
            self.status.text = str(exc)
        finally:
            if self.process is not None and self.process.returncode is None:
                self.process.terminate()
                await self.process.wait()
            self.process = None
            self.running = False
            self.run_button.enable()
