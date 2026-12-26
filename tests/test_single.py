import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

APP = str(Path(__file__).resolve().parents[1] / "app")
CODE = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
import single
single.LOCK, single.SHOW = (os.path.join(sys.argv[2], n) for n in ("app.lock", "show.request"))
got = single.claim(at_login="login" in sys.argv)
print(got, flush=True)
if got:
    single.watch(lambda: print("show", flush=True))
    time.sleep(60)
"""


class SingleCopyTests(unittest.TestCase):
    def start(self, folder, *args):
        p = subprocess.Popen([sys.executable, "-c", CODE, APP, folder, *args], stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p, p.stdout.readline().strip()

    def test_second_launch_shows_the_first_and_a_crash_frees_it(self):
        t = tempfile.mkdtemp()
        # on Windows a venv's python.exe has a child that can hold app.lock a moment longer
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        first, got = self.start(t)
        self.assertEqual(got, "True")
        self.assertEqual(self.start(t, "login")[1], "False")
        time.sleep(1)
        self.assertFalse((Path(t) / "show.request").exists())  # a start at login asks for nothing
        self.assertEqual(self.start(t)[1], "False")
        self.assertEqual(first.stdout.readline().strip(), "show")
        first.kill()  # like a crash
        first.wait()
        self.assertEqual(self.start(t)[1], "True")


if __name__ == "__main__":
    unittest.main()
