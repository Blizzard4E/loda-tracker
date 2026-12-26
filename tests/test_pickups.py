import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import engine
import store


BODY = ("Dear user KH123: Your order: YT12345, box number: Z1234567 has arrived at "
        "CCV-Orkide, please set the pick-up method to pick up the goods in time. (Reminder: ...)")
STAMP = "2025-04-03 14:26:04"
NOTICE = {"box": "Z1234567", "place": "CCV-Orkide", "time": STAMP}


def package(**kw):
    return dict({"no": "YT12345", "record_time": "2025-04-01 09:30", "state": "Signed overseas",
                 "timeline": [{"time": "2025-04-02 12:00:00", "event": "Customs release",
                               "shipment": "Z1234567"}]}, **kw)


class PickupTests(unittest.TestCase):
    def test_message_and_timestamp_must_be_paired(self):
        self.assertEqual(list(engine.parse_pickups([BODY, STAMP, "~ No more ~"])), [("YT12345", NOTICE)])
        self.assertEqual(list(engine.parse_pickups([BODY, "unrelated", STAMP, BODY])), [])
        self.assertEqual(list(engine.parse_pickups(["Your order: YT12345 was shipped", STAMP])), [])

    @patch.object(engine, "log")
    def test_only_exact_orders_and_matching_boxes(self, _):
        packages = [package(), package(no="YT1234"), package(no="YT123456"),
                    package(record_time="2025-05-01 09:30"), package(state="Waiting for storage"),
                    package(state="Overseas has been released"), package()]
        packages[-1]["timeline"][0]["shipment"] = "Z7654321"
        with patch.object(engine, "read_pickups", return_value={("YT12345", NOTICE["box"]): NOTICE}):
            engine.check_pickups(packages)
        self.assertEqual([p.get("pickup_notice") for p in packages], [NOTICE] + [None]*6)

    def test_stages(self):
        self.assertEqual(store.describe(package())["stage"], "arrived")
        p = package(pickup_notice=NOTICE)
        self.assertEqual(store.describe(p)["stage"], "ready")
        p["timeline"].append({"event": "Self pickup", "time": "2025-04-04 11:00:00"})
        self.assertEqual(store.describe(p)["stage"], "picked")
        self.assertIsNone(store.describe(p)["pickup_notice"])

    def test_confirmed_once_preserved_when_inbox_unavailable_then_cleared(self):
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(
                store, **{k: str(Path(tmp) / k) for k in ("LATEST", "ORDERS", "HISTORY", "RUNLOG")}):
            store.save_check([package()])
            self.assertEqual(store.save_check([package(pickup_notice=NOTICE)])["changed"], ["YT12345"])
            with patch.object(engine, "read_pickups", side_effect=engine.Stop("unavailable")), patch.object(engine, "log"):
                packages = [package()]
                engine.check_pickups(packages)
                self.assertEqual(store.save_check(packages)["changed"], [])
            self.assertEqual(store.view()["counts"]["ready"], 1)
            store.save_check([package(state="Overseas has been released")])
            self.assertEqual(store.view()["counts"]["ready"], 0)
            self.assertEqual(store.view()["counts"]["picked"], 1)
