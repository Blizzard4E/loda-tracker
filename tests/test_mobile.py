"""The Android app's Python layer (android/app/src/main/python/mobile.py), with a stand-in for Kotlin."""
import json, os, sys, unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "app")]
sys.path.append(str(HERE.parent / "android" / "app" / "src" / "main" / "python"))
import mobile
import store
from test_neon import DataCase


class Web:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def eval(self, script, seconds):
        self.asked.append(script)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


class Kotlin:
    def __init__(self, web=None):
        self.web, self.drawn = web, []

    def browser(self):
        return self.web

    def drawWidgets(self, text):
        self.drawn.append(json.loads(text))


class BrowserTests(unittest.TestCase):
    def ask(self, expression, *answers):
        self.web = Web(*answers)
        with patch.object(mobile, "native", Kotlin(self.web)):
            return mobile.Browser().cdp("Runtime.evaluate", {"expression": expression}, 10)

    def test_a_dropped_answer_is_asked_again_only_when_that_is_safe(self):
        lost = TimeoutError()
        self.assertEqual(self.ask("JSON.stringify(__loda.next(null, {}))", lost, lost, '{"v": "x"}'), {"result": {"value": "x"}})
        for risky in ('JSON.stringify(__loda.press("login", null))', 'JSON.stringify(__loda.fill("u", "SECRET"))'):
            with self.assertRaisesRegex(RuntimeError, "did not answer") as e:
                self.ask(risky, lost, '{"v": 1}')
            self.assertEqual(len(self.web.asked), 1)
            self.assertNotIn("SECRET", str(e.exception))

    def test_errors_in_the_page_are_reported(self):
        self.assertIn("exceptionDetails", self.ask("nope()", '{"e": "ReferenceError: nope"}'))
        self.assertEqual(self.ask("undefined", "{}"), {"result": {"value": None}})


class PhoneTests(DataCase):
    def test_widgets_show_the_right_orders_and_nothing_private(self):
        w = mobile.widgets()
        self.assertEqual({k: g["count"] for k, g in w["groups"].items()}, {"ready": 1, "way": 1, "outside": 2})
        lamp = w["groups"]["ready"]["items"][0]
        self.assertEqual((lamp["name"], lamp["side"], [t["name"] for t in lamp["tags"]]), ("Lamp", "Dec 5", ["TagA", "TagB"]))
        self.assertIn("ends in GONE", [i["side"] for i in w["groups"]["outside"]["items"]])
        self.assertEqual((lamp["at"], lamp["left"]), (4, "Pick it up now"))
        self.assertEqual(w["orders"][0]["no"], "BOTH")  # ready, so it comes first
        self.assertNotIn("GONE", [o["no"] for o in w["orders"]])
        self.assertNotIn("CCV", json.dumps(w))
        self.assertTrue(w["dark"])

    def test_screens_can_only_use_commands(self):
        kotlin = Kotlin()
        with patch.object(mobile, "native", kotlin), patch.object(mobile, "app", mobile._phone()):
            self.assertEqual(json.loads(mobile.call("save_order", '["NEW1", "Hat", ["TagA"]]')), {"ok": True, "no": "NEW1"})
            self.assertEqual(len(kotlin.drawn), 1)
            for bad in ("_attempt", "_sync", "check", "__class__", "nothing"):
                with self.assertRaises(ValueError):
                    mobile.call(bad, "[]")

    def test_white_text_is_readable_on_every_tag(self):
        for c in store.TAG_PALETTE + ["#ffffff", "#000000"]:
            rgb = [int(mobile.solid(c)[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            light = sum((x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4) * w for x, w in zip(rgb, (0.2126, 0.7152, 0.0722)))
            self.assertGreater(1.05 / (light + 0.05), 4.45, c)


if __name__ == "__main__":
    unittest.main()
