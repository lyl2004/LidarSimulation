import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import path_resolver
from path_resolver import resolve_mie_python_executable


class PythonExecutableResolverTests(unittest.TestCase):
    def test_environment_python_path_keeps_virtualenv_symlink(self):
        candidate = sys.executable
        with (
            patch.dict(os.environ, {'LIDAR_MIE_PYTHON': candidate}),
            patch.object(path_resolver, '_get_project_root', return_value=ROOT),
            patch.object(Path, 'resolve', side_effect=AssertionError('must preserve symlink')),
        ):
            self.assertEqual(resolve_mie_python_executable(), str(Path(candidate).absolute()))


if __name__ == '__main__':
    unittest.main()
