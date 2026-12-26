import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main
import store
import tidy


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.runs = self.dir / "runs"
        paths = {"ORDERS": "orders.json", "LATEST": "latest.json", "HISTORY": "history.jsonl", "SETTINGS": "settings.json",
                 "RUNLOG": "runs.jsonl", "ERRSTATE": "errors.json", "TAGS": "tags.json"}
        for p in (patch.multiple(store, **{k: str(self.dir / v) for k, v in paths.items()}),
                  patch.object(tidy.android, "DATA", str(self.dir)), patch.object(tidy.android, "SETUP_LOG", str(self.dir / "setup.log"))):
            p.start()
            self.addCleanup(p.stop)

    def add(self, n, ok=False, recorded=True):
        run_id = f"20250101-{n:06d}"
        (self.runs / run_id).mkdir(parents=True)
        (self.runs / run_id / ("journal.log" if ok else "report.txt")).write_text("reason: x\n")
        if recorded:
            store.record_run(run_id, ok)
        return run_id

    def left(self):
        return sorted(p.name for p in self.runs.iterdir())


class TidyTests(Folder):
    def test_only_the_newest_errors_and_five_good_runs_stay(self):
        bad = [self.add(n) for n in range(30)]
        good = [self.add(100 + n, ok=True) for n in range(8)]
        store.update_error_state(recovered=bad[:3] + bad[-2:])  # both kinds count
        running = self.add(200, recorded=False)
        for odd in ("notes", "20250101-000000-copy", "2025"):
            (self.runs / odd).mkdir()
        tidy.after_check()
        self.assertEqual(self.left(), sorted(bad[-20:] + good[-5:] + [running, "notes", "20250101-000000-copy", "2025"]))
        self.assertEqual([r["id"] for r in tidy.errors()], bad[-20:])
        self.assertEqual(len(store.runs()), 38)  # the history of runs stays
        store.save_settings(keep_errors=5)
        self.assertEqual(len(tidy.over(5)), 15)
        tidy.after_check()
        self.assertEqual([r["id"] for r in tidy.errors()], bad[-5:])

    def test_the_newest_failure_always_stays(self):
        bad = [self.add(n) for n in range(3)]
        self.assertEqual(tidy.over(0), bad[:2])

    def test_a_locked_folder_is_tried_again_next_time(self):
        bad = [self.add(n) for n in range(7)]
        store.save_settings(keep_errors=5)
        real = tidy.shutil.rmtree
        with patch.object(tidy.shutil, "rmtree", lambda p, **kw: None if p.endswith(bad[0]) else real(p, **kw)):
            tidy.after_check()
        self.assertEqual(self.left(), [bad[0]] + bad[2:])
        self.assertEqual(tidy.errors()[0]["id"], bad[0])  # still listed: nothing hidden is left behind
        tidy.after_check()
        self.assertEqual(self.left(), bad[2:])

    def test_nothing_outside_runs_can_be_removed(self):
        (self.dir / "20250101-000001").mkdir()
        for bad in ("..", "../20250101-000001", "", ".", "20250101-000001/../.."):
            self.assertFalse(tidy.remove_run(bad))
        self.assertTrue((self.dir / "20250101-000001").exists())

    def test_it_never_fails_a_check(self):
        with patch.object(tidy, "old_runs", side_effect=RuntimeError), patch.object(tidy, "logs", side_effect=OSError):
            tidy.after_check()

    def test_logs_keep_their_newest_half(self):
        log = self.dir / "a.log"
        lines = [f"line {n:05d}\n" for n in range(1000)]
        log.write_bytes("".join(lines).encode())
        tidy.trim(str(log), limit=20000)
        self.assertEqual(log.stat().st_size, 11000)  # under the limit: untouched
        tidy.trim(str(log), limit=5000)
        kept = log.read_text().splitlines(True)
        self.assertEqual(kept, lines[-len(kept):])
        self.assertTrue(480 < len(kept) <= 500)
        tidy.trim(str(self.dir / "missing.log"))
        with patch.object(store.os, "replace", side_effect=OSError):  # open in another program
            tidy.trim(str(log), limit=10)
        self.assertEqual(log.read_text().splitlines(True), kept)
        self.assertEqual([p.name for p in self.dir.glob("*.tmp")], [])

    def test_old_errors_are_still_listed_after_the_run_log_was_cut(self):
        first = self.add(1)
        with open(store.RUNLOG, "a") as f:
            f.writelines(json.dumps({"id": f"20250102-{n:06d}", "ok": True, "at": "2025-01-02T00:00:00"}) + "\n" for n in range(300))
        last = self.add(2)
        with patch.object(tidy.trim, "__defaults__", (10000, None)):
            tidy.logs()
        self.assertLess(len(store.runs()), 200)
        self.assertEqual([r["id"] for r in tidy.errors()], [first, last])


class WayTests(Folder):
    """run_check: which way is used, and what the result changes."""
    def check(self, way, results, retries=0):
        used = []

        class Process:
            def __init__(p, args, **kw):
                used.append(args[-1].split("=")[1])
                p.ok = results.pop(0)
                p.stdout = iter(())

            def wait(p):
                self.add(500 + len(used) + len(store.runs()), ok=p.ok)
                return 0 if p.ok else 1
        api = main.Api()
        with patch.object(main.subprocess, "Popen", Process), patch.object(main.lodaweb, "way", lambda: way), \
                patch.object(main.time, "sleep", lambda s: None), patch.object(api._sync, "changed"), \
                patch.object(main.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda s: target()})()):
            api.run_check(retries=retries)
        self.assertFalse(api.check["running"])
        return used, api.check["ok"]

    def test_first_good_web_check_ends_the_phone(self):
        self.assertEqual(self.check("try", [True]), (["web"], True))
        self.assertEqual(store.settings()["way"], "web")

    def test_phone_steps_in_when_the_web_fails(self):
        self.assertEqual(self.check("try", [False, True]), (["web", "phone"], True))
        self.assertIsNone(store.settings()["way"])
        self.assertEqual(len(store.error_state()["recovered"]), 1)

    def test_chosen_way_is_the_only_one(self):
        self.assertEqual(self.check("web", [False, False], retries=1), (["web", "web"], False))
        self.assertEqual(self.check("phone", [False]), (["phone"], False))
        self.assertIsNone(store.settings()["way"])


if __name__ == "__main__":
    unittest.main()
