"""The app and the installer must show the same version."""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import version


class VersionTests(unittest.TestCase):
    def test_one_version_everywhere(self):
        self.assertRegex(version.info()["version"], r"^\d+\.\d+\.\d+$")
        self.assertIn(r"app\version.txt", (ROOT / "packaging/windows/LodaTracker.iss").read_text(encoding="utf-8"))
        self.assertIn(r"build\version.txt;.", (ROOT / "build_windows.bat").read_text(encoding="utf-8"))
        self.assertIn("source code", version.text())


if __name__ == "__main__":
    unittest.main()
