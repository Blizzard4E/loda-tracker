import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = str(Path(__file__).resolve().parents[1] / "app")
sys.path.insert(0, APP)
import store

FILES = {"ORDERS": "orders.json", "SETTINGS": "settings.json", "TAGS": "tags.json",
         "LATEST": "latest.json", "HISTORY": "history.jsonl", "RUNLOG": "runs.jsonl"}
OLD_ORDERS = {
    "A1": {"name": "Lamp", "tags": ["Gifts", "shop", "Shop"], "added": "2026-12-01T10:00:00"},
    "A2": {"name": "ឈ្មោះ", "tags": ["Gifts"], "added": "2026-12-02T10:00:00", "auto": True},
    "A3": {"name": "", "tags": [], "added": "2026-12-03T10:00:00"},
}
OLD_SETTINGS = {"setup_done": True, "check_times": ["09:00"], "port": 47813, "theme": "light",
                "tag_colors": {"Gifts": "#123456", "Unused": "#abcdef"},
                "filter": {"stage": "all", "tag": "Gifts", "search": "", "sort": "name"}}


class TagTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        p = patch.multiple(store, **{k: str(self.dir / f) for k, f in FILES.items()})
        p.start()
        self.addCleanup(p.stop)

    def old_data(self):
        for name, data in (("orders.json", OLD_ORDERS), ("settings.json", OLD_SETTINGS)):
            (self.dir / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (self.dir / "latest.json").write_text('{"checked_at": "x", "packages": []}')
        (self.dir / "runs.jsonl").write_text('{"id": "1", "ok": true}\n')
        (self.dir / "login.bin").write_bytes(b"\x00secret")

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.dir.iterdir() if p.name != "data.lock"}

    def check_migrated(self):
        tags, orders, settings = store.tags(), store.orders(), store.settings()
        name = lambda i: tags[i]["name"]
        self.assertEqual({no: dict(o, tags=[name(t) for t in o["tags"]]) for no, o in orders.items()}, OLD_ORDERS)
        self.assertEqual(sorted(t["name"] for t in tags.values()), ["Gifts", "Shop", "Unused", "shop"])
        color = {t["name"]: t["color"] for t in tags.values()}
        self.assertEqual((color["Gifts"], color["Unused"]), ("#123456", "#abcdef"))
        self.assertEqual(color["Shop"], store.auto_color("Shop"))
        self.assertEqual(name(settings["filter"]["tag"]), "Gifts")
        self.assertEqual(settings["filter"]["sort"], "name")
        for k in ("setup_done", "check_times", "port", "theme"):
            self.assertEqual(settings[k], OLD_SETTINGS[k])
        self.assertNotIn("tag_colors", settings)
        self.assertEqual(settings["data_version"], store.DATA_VERSION)
        for f, want in (("orders", OLD_ORDERS), ("settings", OLD_SETTINGS)):
            backups = list(self.dir.glob(f + ".backup-*.json"))
            self.assertTrue(backups)
            for b in backups:
                self.assertEqual(json.loads(b.read_text(encoding="utf-8")), want)

    def test_migration_keeps_everything_and_runs_once(self):
        self.old_data()
        before = self.snapshot()
        store.prepare()
        self.check_migrated()
        after = self.snapshot()
        for f in ("latest.json", "runs.jsonl", "login.bin"):
            self.assertEqual(after[f], before[f])
        store.prepare()
        self.assertEqual(self.snapshot(), after)

    def test_crash_at_any_write_continues_next_time(self):
        real = store._write_bytes
        for stop_at in range(1, 6):  # two backups, tags, orders, settings
            with self.subTest(write=stop_at):
                for p in self.dir.iterdir():
                    p.unlink()
                self.old_data()
                n = 0

                def crash(path, raw):
                    nonlocal n
                    n += 1
                    if n == stop_at:
                        raise KeyboardInterrupt
                    real(path, raw)
                with patch.object(store, "_write_bytes", crash), self.assertRaises(KeyboardInterrupt):
                    store.prepare()
                ids = set(store.tags())
                store.prepare()
                self.check_migrated()
                self.assertTrue(ids <= set(store.tags()))

    def test_two_processes_at_once(self):
        self.old_data()
        code = "import sys; sys.path.insert(0, sys.argv[1]); import store, os\n" \
               "for k in ('ORDERS','SETTINGS','TAGS','LATEST'): setattr(store, k, os.path.join(sys.argv[2], k.lower() + '.json'))\n" \
               "store.prepare()"
        ps = [subprocess.Popen([sys.executable, "-c", code, APP, str(self.dir)]) for _ in range(4)]
        self.assertEqual([p.wait(60) for p in ps], [0] * 4)
        self.check_migrated()
        self.assertEqual(len(list(self.dir.glob("orders.backup-*.json"))), 1)

    def test_unreadable_data_changes_nothing(self):
        good = {"orders.json": json.dumps(OLD_ORDERS), "settings.json": json.dumps(OLD_SETTINGS)}
        for bad in ({"orders.json": '{"A1": {"na'}, {"orders.json": ""}, {"orders.json": "[]"},
                    {"orders.json": '{"A1": 3}'}, {"settings.json": "{"}, {"tags.json": "{"}):
            with self.subTest(bad):
                for p in self.dir.iterdir():
                    p.unlink()
                for name, text in {**good, **bad}.items():
                    (self.dir / name).write_text(text)
                before = self.snapshot()
                self.assertRaises(store.DataError, store.prepare)
                self.assertEqual(self.snapshot(), before)

    def test_full_disk_keeps_originals(self):
        self.old_data()
        before = self.snapshot()
        with patch.object(store, "_write_bytes", side_effect=OSError(28, "No space left")):
            self.assertRaisesRegex(store.DataError, "original files were kept", store.prepare)
        self.assertEqual(self.snapshot(), before)

    def test_data_folder_that_cannot_be_written(self):
        with patch.object(store, "ORDERS", str(self.dir / "gone" / "orders.json")):
            self.assertRaisesRegex(store.DataError, "data folder", store.prepare)

    def test_lost_tags_or_newer_data_is_refused(self):
        self.old_data()
        store.prepare()
        tags = (self.dir / "tags.json").read_bytes()
        (self.dir / "tags.json").unlink()
        self.assertRaisesRegex(store.DataError, "tags.json", store.prepare)
        (self.dir / "tags.json").write_bytes(tags)
        store.save_settings(data_version=99)
        self.assertRaisesRegex(store.DataError, "newer", store.prepare)

    def test_new_install(self):
        store.prepare()
        self.assertEqual((store.orders(), store.tags()), ({}, {}))
        self.assertEqual(store.settings()["data_version"], store.DATA_VERSION)
        self.assertFalse(list(self.dir.glob("*backup*")))

    def test_typing_names_and_renaming(self):
        store.prepare()
        store.upsert_order("A1", "Lamp", ["Shop", " Gifts "])
        store.upsert_order("A2", "Cup", ["Shop", "shop"])
        ids = {t["name"]: t["id"] for t in store.view()["tags"]}
        self.assertEqual(sorted(ids), ["Gifts", "Shop", "shop"])
        store.rename_tag(ids["Shop"], "Store")
        store.upsert_order("A3", "", ["Store"])
        self.assertEqual(store.orders()["A3"]["tags"], [ids["Shop"]])
        self.assertIn(ids["Shop"], store.orders()["A1"]["tags"])
        self.assertRaisesRegex(ValueError, "already have a tag called Gifts", store.rename_tag, ids["Shop"], "Gifts")
        self.assertRaises(ValueError, store.rename_tag, ids["Shop"], "  ")
        store.set_tag_color(ids["Shop"], "#010203")
        self.assertEqual(store.tags()[ids["Shop"]], {"name": "Store", "color": "#010203"})
        self.assertRaises(ValueError, store.set_tag_color, ids["Shop"], "red;}")
        store.set_tag_color(ids["Shop"], None)
        self.assertEqual(store.tags()[ids["Shop"]]["color"], store.auto_color("Store"))

    def test_automatic_colours_match_the_page(self):
        js = (Path(APP) / "ui" / "app.js").read_text(encoding="utf-8")
        block = js[js.index("const TAG_PALETTE"):js.index("];", js.index("const TAG_PALETTE"))]
        import re
        self.assertEqual(re.findall(r"#[0-9a-f]{6}", block), store.TAG_PALETTE)


if __name__ == "__main__":
    unittest.main()
