import hashlib
import io
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import android
import engine
import loda
import main
import store

GOOD, BAD = b"Loda's certificate", b"somebody else's certificate"
CERT = hashlib.sha256(GOOD).hexdigest()
V2, V3 = 0x7109871A, 0xF05368C0
PAGE = 'x,[[["%s"]],[[[37]],[[[26,"8.0"]]]]],null'


def items(*parts):
    return b"".join(struct.pack("<I", len(p)) + p for p in parts)


def manifest(package, code, name, utf8):
    """A binary AndroidManifest.xml with only the <manifest> element."""
    texts = ["versionCode", "versionName", "package", "manifest", package, name]
    pool, offsets = b"", []
    for t in texts:
        offsets.append(len(pool))
        raw = t.encode("utf-8" if utf8 else "utf-16-le")
        pool += bytes([len(t), len(raw)]) + raw + b"\0" if utf8 else struct.pack("<H", len(t)) + raw + b"\0\0"
    pool += b"\0" * (-len(pool) % 4)
    start = 28 + 4 * len(texts)
    strings = struct.pack("<HHIIIIII", 1, 28, start + len(pool), len(texts), 0, 0x100 if utf8 else 0, start, 0) \
        + struct.pack(f"<{len(texts)}I", *offsets) + pool
    ids = struct.pack("<HHIII", 0x180, 8, 16, 0x0101021B, 0x0101021C)
    none = 0xFFFFFFFF
    attrs = b"".join(struct.pack("<IIIHBBI", none, n, none, 8, 0, kind, v)
                     for n, kind, v in ((0, 0x10, code), (1, 3, 5), (2, 3, 4)))
    body = struct.pack("<IIIIHHHHHH", 1, none, none, 3, 20, 20, 3, 0, 0, 0) + attrs
    element = struct.pack("<HHI", 0x102, 16, 8 + len(body)) + body
    x = strings + ids + element
    return struct.pack("<HHI", 3, 8, 8 + len(x)) + x


def apk(package=android.LODA_PKG, code=70330, name="7.3.3", signed=((V2, GOOD),), utf8=True):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("AndroidManifest.xml", manifest(package, code, name, utf8))
    raw = out.getvalue()
    if not signed:
        return raw
    pairs = b""
    for scheme, cert in signed:
        signer = items(items(items(b"digest"), items(cert), b""), b"signature", b"key")
        value = items(items(signer))
        pairs += struct.pack("<QI", 4 + len(value), scheme) + value
    size = len(pairs) + 24
    block = struct.pack("<Q", size) + pairs + struct.pack("<Q", size) + b"APK Sig Block 42"
    end = raw.rfind(b"PK\5\6")
    at = struct.unpack_from("<I", raw, end + 16)[0]
    return raw[:at] + block + raw[at:end + 16] + struct.pack("<I", at + len(block)) + raw[end + 20:]


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for p in (patch.object(loda, "CERT", CERT), patch.object(android, "DATA", folder.name),
                  patch.object(android, "log"),
                  patch.object(store, "SETTINGS", str(self.dir / "settings.json"))):
            p.start()
            self.addCleanup(p.stop)

    def file(self, raw):
        p = self.dir / "picked é.apk"
        p.write_bytes(raw)
        return str(p)


class FileTests(Base):
    def test_loda_is_accepted(self):
        for utf8 in (True, False):
            self.assertEqual(loda.check_file(self.file(apk(utf8=utf8))),
                             {"package": android.LODA_PKG, "code": 70330, "name": "7.3.3"})
        loda.check_file(self.file(apk(signed=((V2, GOOD), (V3, GOOD)))))

    def refused(self, raw, why):
        with self.assertRaisesRegex(loda.LodaError, why):
            loda.check_file(self.file(raw))

    def test_wrong_package(self):
        self.refused(apk("com.anhe.loda2"), "different app")

    def test_wrong_certificate(self):
        self.refused(apk(signed=((V2, BAD),)), "signed by Loda")
        self.refused(apk(signed=()), "signed by Loda")
        # Android would use v3 here, so a right v2 doesn't help
        self.refused(apk(signed=((V2, GOOD), (V3, BAD))), "signed by Loda")

    def test_not_an_app_file(self):
        good = apk()
        for raw in (b"", b"hello", good[:200], good[:-30]):
            self.refused(raw, "isn't an Android app file")
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("AndroidManifest.xml", "<manifest package='com.anhe.loda'/>")
        self.refused(out.getvalue(), "isn't an Android app file")

    def test_damage_never_gets_through_or_crashes(self):
        good = apk()
        for i in range(0, len(good), 3):
            raw = bytearray(good)
            raw[i] ^= 0xFF
            try:
                self.assertEqual(loda.check_file(self.file(bytes(raw)))["package"], android.LODA_PKG)
            except loda.LodaError:
                pass


class Phone:
    """A pretend adb with one app on it."""

    def __init__(self, code=None, name="", signer=GOOD, answer="Success", new=None):
        self.app, self.signer, self.answer, self.new, self.calls = code and (code, name), signer, answer, new, []

    def __call__(self, *a, timeout=30):
        a = a[2:]
        self.calls.append(a)
        out, ok = "", 0
        if a[:3] == ("shell", "dumpsys", "package"):
            out = "versionCode=%s minSdk=26\n versionName=%s\n" % self.app if self.app else "Unable to find package"
        elif a[0] == "install":
            out, ok = self.answer, int(self.answer != "Success")
            if not ok:
                self.app = self.new
        elif a[:3] == ("shell", "pm", "get-app-links"):
            h = hashlib.sha256(self.signer).hexdigest().upper()
            out = "Signatures: [%s]" % ":".join(h[i:i + 2] for i in range(0, 64, 2))
        elif a[0] == "uninstall":
            self.app = None
        return subprocess.CompletedProcess(a, ok, out, "")

    def did(self, what):
        return any(c[0] == what for c in self.calls)


class InstallTests(Base):
    def install(self, phone, raw):
        with patch.object(android, "adb", phone):
            return loda.install("emulator-5554", self.file(raw))

    def test_first_install_and_update(self):
        for before in (Phone(new=(70330, "7.3.3")), Phone(70100, "7.1.0", new=(70330, "7.3.3"))):
            self.assertEqual(self.install(before, apk())["name"], "7.3.3")
            self.assertTrue([c for c in before.calls if c[:2] == ("install", "-r")])
            self.assertFalse(before.did("uninstall"))
        self.assertFalse((self.dir / "downloads" / "loda.apk").exists())

    def test_older_version_is_refused(self):
        phone = Phone(70400, "7.4.0")
        with self.assertRaisesRegex(loda.LodaError, "older than the 7.4.0"):
            self.install(phone, apk())
        self.assertFalse(phone.did("install"))

    def test_wrong_file_never_reaches_the_phone(self):
        for raw in (apk("com.other"), apk(signed=((V2, BAD),))):
            phone = Phone()
            with self.assertRaises(loda.LodaError):
                self.install(phone, raw)
            self.assertFalse(phone.did("install"))

    def test_androids_answer_is_final(self):
        with self.assertRaisesRegex(loda.LodaError, "damaged or was changed"):
            self.install(Phone(answer="Failure [INSTALL_PARSE_FAILED_NO_CERTIFICATES]".replace("PARSE_FAILED", "FAILED")), apk())
        phone = Phone(signer=BAD, new=(70330, "7.3.3"))
        with self.assertRaisesRegex(loda.LodaError, "wasn't kept"):
            self.install(phone, apk())
        self.assertTrue(phone.did("uninstall"))


class VersionTests(Base):
    def test_page(self):
        self.assertEqual(loda.parse_page(PAGE % "7.3.3"), "7.3.3")
        self.assertEqual(loda.parse_page(PAGE % "7.10" + PAGE % "7.10"), "7.10")
        for page in ("", "<html>sorry</html>", '[[["7.3.3"]]]', PAGE % "7.3.3" + PAGE % "8.0", PAGE % "<b>7</b>"):
            self.assertIsNone(loda.parse_page(page))
        with patch.object(loda.urllib.request, "urlopen", side_effect=OSError):
            self.assertIsNone(loda.newest())

    def test_newer(self):
        self.assertTrue(loda.is_newer("7.10.0", "7.9.9") and loda.is_newer("7.3.3.1", "7.3.3"))
        for new, old in (("7.3.3", "7.3.3"), ("7.3", "7.3.0"), ("7.2", "7.3"), (None, "7.3"), ("7.4", None), ("x", "7")):
            self.assertFalse(loda.is_newer(new, old))

    def api(self, **settings):
        store.save_settings(setup_done=True, **settings)
        api = main.Api()
        api._tray = Mock()
        return api

    def test_optional_then_not_now_then_a_newer_one(self):
        api = self.api(loda_installed="7.3.3")
        with patch.object(loda, "newest", return_value="7.4.0") as ask:
            api._ask_newest()
            api._ask_newest()
            self.assertEqual(ask.call_count, 1)  # once a day
        s = api.loda_state()
        self.assertTrue(s["update"] and not s["required"] and not s["hidden"])
        self.assertTrue(api.loda_not_now()["hidden"])
        api._tray.notify.assert_not_called()
        store.save_settings(loda_newest="7.5.0")
        self.assertFalse(api.loda_state()["hidden"])

    def test_unreadable_page_is_silent_and_waits_a_day(self):
        api = self.api(loda_installed="7.3.3")
        with patch.object(loda, "newest", return_value=None) as ask:
            api._ask_newest()
            api._ask_newest()
            self.assertEqual(ask.call_count, 1)
        self.assertFalse(api.loda_state()["update"])

    def test_required_tells_once_per_version(self):
        api = self.api(loda_installed="7.3.3", loda_newest="7.4.0", loda_not_now="7.4.0", loda_failed=True, way="phone")
        self.assertTrue(api.loda_state()["required"])
        api._tell_if_required()
        api._tell_if_required()
        self.assertEqual(api._tray.notify.call_count, 1)
        store.save_settings(loda_newest="7.5.0")
        api._tell_if_required()
        self.assertEqual(api._tray.notify.call_count, 2)
        store.save_settings(loda_installed="7.5.0")
        self.assertFalse(api.loda_state()["update"])

    def test_error_text_says_it_plainly(self):
        store.save_settings(loda_installed="7.3.3", loda_newest="7.4.0")
        self.assertIn("the phone has 7.3.3 and the newest is 7.4.0", engine.outdated_note())
        store.save_settings(loda_installed="7.4.0")
        self.assertEqual(engine.outdated_note(), "")

    def test_unknown_version_never_stops_a_check(self):
        with patch.object(loda, "installed", side_effect=subprocess.TimeoutExpired("adb", 1)):
            engine.note_loda("emulator-5554")
        with patch.object(loda, "installed", return_value=None), \
                patch.object(android, "phone_serial", return_value="emulator-5554"):
            with patch.object(android, "loda_installed", return_value=True):
                engine.note_loda("emulator-5554")
            with patch.object(android, "loda_installed", return_value=False), \
                    self.assertRaisesRegex(engine.Stop, "isn't installed"):
                engine.note_loda("emulator-5554")

    def test_no_check_during_an_install(self):
        api = self.api()
        api.loda_job["running"] = True
        self.assertIn("being installed", api.run_check()["error"])
        self.assertIn("being installed", api.open_phone()["error"])
        self.assertFalse(api.check["running"])


class PermissionTests(unittest.TestCase):
    def test_only_dont_allow_is_ever_picked(self):
        def button(package, name):
            return ET.Element("node", {"package": package, "resource-id": "com.android.permissioncontroller:id/" + name})
        controller = "com.google.android.permissioncontroller"
        allow = button(controller, "permission_allow_button")
        for name in ("permission_deny_button", "permission_deny_and_dont_ask_again_button"):
            deny = button(controller, name)
            with patch.object(engine, "nodes", return_value=[allow, deny]):
                self.assertIs(engine.permission_button(), deny)
        for ns in ([allow], [button(engine.PKG, "permission_deny_button")]):
            with patch.object(engine, "nodes", return_value=ns):
                self.assertIsNone(engine.permission_button())


if __name__ == "__main__":
    unittest.main()
