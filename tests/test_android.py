import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import android
import engine


def result(text):
    return subprocess.CompletedProcess([], 0, stdout=text, stderr="")


class EmulatorSelectionTests(unittest.TestCase):
    def test_no_fallback_to_usb_or_offline_device(self):
        devices = result("List of devices attached\nUSB123\tdevice\nemulator-5554\toffline\n")
        with patch.object(android, "adb", return_value=devices) as adb:
            self.assertFalse(android.phone_running())
            self.assertFalse(android.loda_installed())
            with self.assertRaises(RuntimeError):
                android.launch_loda()
            android.stop_phone()
            self.assertEqual(adb.call_args_list, [call("devices", timeout=10)] * 4)

    def test_only_exact_avd_name_matches(self):
        devices = result("USB123\tdevice\nemulator-5554\tdevice\nemulator-5556\tdevice\n")
        with patch.object(android, "adb", side_effect=[
            devices, result("loda-backup\nOK\n"), result("loda\r\nOK\r\n")
        ]) as adb:
            self.assertEqual(android.phone_serial(), "emulator-5556")
            self.assertEqual(adb.call_args_list[1:], [
                call("-s", s, "emu", "avd", "name", timeout=5)
                for s in ("emulator-5554", "emulator-5556")
            ])

    def test_boot_waits_for_loda_then_targets_it(self):
        serial = "emulator-5556"
        proc = Mock()
        proc.poll.return_value = None
        with patch.object(android.subprocess, "Popen", return_value=proc), \
                patch.object(android.time, "sleep"), \
                patch.object(android, "phone_serial", side_effect=[None, serial, serial, serial]), \
                patch.object(android, "adb", side_effect=[result(""), result("0"), result("1")]) as adb:
            self.assertEqual(android.start_phone(False, android.os.devnull), serial)
            boot = call("-s", serial, "shell", "getprop", "sys.boot_completed", timeout=10)
            self.assertEqual(adb.call_args_list, [call("start-server"), boot, boot])

    def test_setup_automation_and_shutdown_are_scoped(self):
        serial = "emulator-5560"
        with patch.object(android, "phone_serial", return_value=serial), \
                patch.object(android, "adb", return_value=result(android.LODA_PKG)) as adb, \
                patch.object(engine.u2, "connect") as connect:
            self.assertTrue(android.loda_installed())
            android.launch_loda()
            engine.connect(serial)
            android.stop_phone(timeout=0)
            connect.assert_called_once_with(serial)
            self.assertEqual([c.args[:3] for c in adb.call_args_list], [
                ("-s", serial, "shell"), ("-s", serial, "shell"), ("-s", serial, "shell"), ("-s", serial, "emu")
            ])

    def test_lost_emulator_never_uses_default_device(self):
        with patch.object(android, "phone_serial", return_value=None), \
                patch.object(engine.time, "sleep"), patch.object(engine, "log"), \
                patch.object(engine.u2, "connect") as connect:
            with self.assertRaises(RuntimeError):
                engine.connect("emulator-5554")
            connect.assert_not_called()
