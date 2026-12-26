import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import credentials
import engine
from PIL import Image


def node(cls, box, **kw):
    return ET.Element("node", {"package": engine.PKG, "class": "android.widget." + cls, "bounds": box, **kw})


USER = node("EditText", "[231,679][934,797]", password="false")
PASS = node("EditText", "[231,857][934,975]", password="true")
REMEMBER = node("CheckBox", "[105,1036][454,1096]", text="Remember me")


class LoginTests(unittest.TestCase):
    def test_form_must_match_exactly(self):
        self.assertEqual(engine.login_form([USER, PASS, REMEMBER]), (USER, PASS, REMEMBER))
        self.assertIsNone(engine.login_form([PASS, USER, REMEMBER]))
        self.assertIsNone(engine.login_form([USER, PASS]))
        self.assertIsNone(engine.login_form([USER, USER, PASS, REMEMBER]))
        moved = node("EditText", "[231,1857][934,1975]", password="true")
        self.assertIsNone(engine.login_form([USER, moved, REMEMBER]))

    def test_only_loda_notification_popup_is_cancelled(self):
        title = node("TextView", "[196,1038][887,1101]", text="Enable Notifications")
        no, yes = node("Button", "[149,1353][543,1485]", text="取消"), node("Button", "[540,1353][931,1485]", text="确定")
        self.assertIs(engine.notice_cancel([title, no, yes]), no)
        self.assertIsNone(engine.notice_cancel([no, yes]))  # some other question
        self.assertIsNone(engine.notice_cancel([title, yes]))
        self.assertIsNone(engine.notice_cancel([title, no, no, yes]))

    def test_button_colour_tells_empty_from_filled(self):
        pale, red = (Image.new("RGB", (1080, 2400), c) for c in ((255, 160, 178), (255, 70, 101)))
        self.assertTrue(engine.login_button_pale(pale) and not engine.login_button_showing(pale))
        self.assertTrue(engine.login_button_showing(red) and not engine.login_button_pale(red))

    @unittest.skipUnless(credentials.SUPPORTED, "Windows only")
    def test_login_is_encrypted_on_disk(self):
        with tempfile.TemporaryDirectory() as t, patch.object(credentials, "PATH", str(Path(t) / "login.bin")):
            self.assertIsNone(credentials.load())
            credentials.save(" 012345678 ", "pässword ")
            self.assertEqual(credentials.load(), ("012345678", "pässword "))
            self.assertNotIn(b"012345678", Path(credentials.PATH).read_bytes())
            credentials.clear()
            self.assertIsNone(credentials.load())
            self.assertRaises(ValueError, credentials.save, "", "x")

    def _run(self, screens, saved=("u", "p"), failures=0):
        """Play a list of screens through open_app_and_login; returns (fill calls, saved failure counts)."""
        seen = iter([s for s in screens for _ in (0, 1)])  # each must be seen twice
        counts = []
        with patch.object(engine, "d"), patch.object(engine, "J"), patch.object(engine, "log"), \
                patch.object(engine.time, "sleep"), patch.object(engine, "screen", lambda: next(seen)), \
                patch.object(engine, "tap_button"), patch.object(engine, "login_button_showing", return_value=False), \
                patch.object(engine.credentials, "load", return_value=saved), \
                patch.object(engine.store, "settings", return_value={"login_failures": failures}), \
                patch.object(engine.store, "save_settings", lambda **k: counts.append(k["login_failures"])), \
                patch.object(engine, "fill_login") as fill:
            engine.open_app_and_login()
        return fill.call_count, counts

    def test_empty_page_is_filled_once_then_logged_in(self):
        self.assertEqual(self._run(["sign_in_required", "login", "me_logged_in"]), (1, [1, 0]))

    def test_stops_without_login_or_after_repeated_failures(self):
        with self.assertRaisesRegex(engine.Stop, "Save your Loda login"):
            self._run(["sign_in_required"], saved=None)
        with self.assertRaisesRegex(engine.Stop, "no longer tried"):
            self._run(["sign_in_required"], failures=3)
        with self.assertRaisesRegex(engine.Stop, "emptied"):
            self._run(["sign_in_required", "login", "sign_in_required"])


if __name__ == "__main__":
    unittest.main()
