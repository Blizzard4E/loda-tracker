import json
import shutil
import subprocess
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

    def test_expected_day_is_learned_from_earlier_packages(self):
        e = lambda time, event: {"time": time, "event": event}
        sent, came = "Sent to overseas warehouse", "Overseas warehouse receipt"
        old = [{"no": f"OLD{n}", "state": "Overseas has been released", "timeline": [e(f"2025-03-0{n} 15:00:00", sent), e(f"2025-03-{10 + n} {at}", came)]}
               for n, at in ((1, "10:20:00"), (2, "11:51:00"), (3, "10:26:00"))]
        new = {"no": "NEW", "state": "Has been sent overseas", "timeline": [e("2025-04-28 15:00:00", sent)]}
        got = lambda *p: store.expected_pickups([*p]).get("NEW")
        self.assertEqual(got(new), {"from": "2025-05-02", "to": "2025-05-04", "time": None, "sure": False})
        self.assertEqual(got(*old, new), {"from": "2025-05-08", "to": "2025-05-08", "time": None, "sure": False})
        named = dict(new, timeline=new["timeline"] + [e("2025-05-03 00:00:00", "Expected to arrive in Cambodia")])
        self.assertEqual(got(named), {"from": "2025-05-03", "to": "2025-05-03", "time": None, "sure": True})
        self.assertEqual(got(*old, named)["time"], "14:00")
        self.assertEqual(got(dict(named, timeline=named["timeline"] + [e("2025-05-04 12:10:00", came)])), {"from": "2025-05-04", "to": "2025-05-04", "time": "15:30", "sure": True})
        self.assertIsNone(got(dict(new, timeline=[])))
        self.assertEqual(set(store.expected_pickups([*old, dict(new, pickup_notice=NOTICE)])), set())
        if shutil.which("node"):  # the iPhone's own copy of the rules
            for packages in ([new], [*old, new], [named], [*old, named], [*old, dict(named, timeline=named["timeline"] + [e("2025-05-04 12:10:00", came)])]):
                db = {"orders": {p["no"]: {"name": "", "tags": [], "added": ""} for p in packages}, "tags": {}, "latest": {"packages": packages}}
                code = "const c=require(process.argv[1]);console.log(JSON.stringify(c.view(JSON.parse(process.argv[2])).items.find((i)=>i.no==='NEW').pickup))"
                r = subprocess.run(["node", "-e", code, str(Path(__file__).resolve().parents[1] / "ios" / "core.js"), json.dumps(db)], capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(r.stdout), got(*packages))

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_words(self):
        r = subprocess.run(["node", str(Path(__file__).with_name("pickup_words.mjs"))], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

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
