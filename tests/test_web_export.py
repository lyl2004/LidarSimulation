import asyncio
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "src")]
try:
    from fastapi import HTTPException
    import nicegui
except ModuleNotFoundError:
    raise unittest.SkipTest("UI 测试请使用 gui Python 环境")

import demo_ui as demo
from wind_ui import WindPanel


class WebExportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.layout = demo.cache_runtime.PathLayout(ROOT, self.root)
        self.enterContext(patch.object(demo.cache_runtime, "LAYOUT", self.layout))
        self.enterContext(patch.dict("os.environ", {"LIDAR_WEB_MODE": "1"}))

    def fixture(self, run_id, value):
        paths = demo.cache_runtime.get_run_paths(run_id)
        paths["data"].mkdir(parents=True)
        paths["figures"].mkdir()
        (paths["data"] / "radiation_fog_power.csv").write_text(
            f"range_m,power_observed_raw\n1,{value}\n2,\n", encoding="utf-8-sig"
        )
        paths["summary"].write_text("{}", encoding="utf-8")
        paths["params"].write_text("{}", encoding="utf-8")
        return paths

    def test_csv_keeps_legacy_power_column_and_reports_empty_files(self):
        paths = self.fixture("default", 3)
        response = demo.export_csv("fig1_RadiationFog.csv", run_id="default")
        self.assertEqual(response.body, b"1,3\r\n")
        with self.assertRaises(HTTPException) as error:
            demo.export_csv("fig1_RadiationFog_SNR.csv", run_id="default")
        self.assertEqual(error.exception.status_code, 404)
        (paths["data"] / "radiation_fog_power.csv").write_text(
            "range_m,power_signal_raw\n1,\n", encoding="utf-8"
        )
        self.assertIsNone(demo._build_csv_bytes("fig1_RadiationFog.csv", paths["data"]))

    def test_zip_uses_requested_run_and_removes_temporary_file(self):
        run_id = "run_20261224_010101"
        self.fixture("default", 3)
        self.fixture(run_id, 7)
        demo.cache_runtime.set_active_view("default")
        response = demo.export_all_zip(run_id=run_id)
        target = Path(response.path)
        try:
            self.assertIn(run_id, response.headers["content-disposition"])
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.read("data/fig1_RadiationFog.csv"), b"1,7\r\n")
                self.assertIn(b"1,7", archive.read("raw_data/radiation_fog_power.csv"))
                self.assertEqual(archive.read("params.json"), b"{}")
                self.assertEqual(archive.read("summary.json"), b"{}")
        finally:
            asyncio.run(response.background())
        self.assertFalse(target.exists())
        with self.assertRaises(HTTPException) as error:
            demo.export_all_zip(run_id="missing")
        self.assertEqual(error.exception.status_code, 404)

    def test_wind_csv_aligns_spectrum_columns_by_frequency(self):
        series = [{"data": [[1, 8], [2, 9]]}, {"data": [[2, 4], [3, 5]]}]
        panel = SimpleNamespace(
            csv_exports={"correlation_fft_spectrum": (
                SimpleNamespace(enabled=True), SimpleNamespace(options={"series": series}),
            )},
            result={"source": {"run_id": "default", "scene": "maritime_haze", "actual_range_m": 1000}},
        )
        with patch("wind_ui.ui.download.content") as download:
            WindPanel.download_chart_csv(panel, "correlation_fft_spectrum", ("频率", "事件谱", "噪声参考"))
        data, filename, media_type = download.call_args.args
        self.assertEqual(data.decode("utf-8-sig"), "频率,事件谱,噪声参考\r\n1,8,\r\n2,9,4\r\n3,,5\r\n")
        self.assertEqual(filename, "wind_maritime_haze_1000m_default_correlation_fft_spectrum.csv")
        self.assertEqual(media_type, "text/csv")
