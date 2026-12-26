import io
import json
import contextlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "app"), str(Path(__file__).resolve().parent)]
import certifi
import credentials
import neon
import pg_local
import store

DSN = f"postgresql://owner:{pg_local.PASSWORD}@ep-test-1.ap-southeast-1.aws.neon.tech/postgres"
FILES = {"ORDERS": "orders.json", "SETTINGS": "settings.json", "TAGS": "tags.json",
         "LATEST": "latest.json", "HISTORY": "history.jsonl", "RUNLOG": "runs.jsonl"}
SECRET_PLACE = "CCV-Orkide"


def step(time, event, **kw):
    return dict({"time": time, "event": event, "place": SECRET_PLACE}, **kw)


class ParseTests(unittest.TestCase):
    def test_paste(self):
        self.assertEqual(neon.parse(f"  psql '{DSN.replace('-1.ap', '-1-pooler.ap')}?sslmode=require&channel_binding=require' "), DSN)
        for bad, why in (("", "postgresql://"), ("hello", "postgresql://"), (None, "postgresql://"),
                         ("postgresql://a:b@db.example.com/x", "isn't from Neon"),
                         ("postgresql://a:b@evil.com/x.neon.tech", "isn't from Neon"),
                         ("postgresql://a:b@xneon.tech/x", "isn't from Neon"),
                         ("postgresql://a@ep.neon.tech/x", "isn't complete"),
                         ("postgresql://a:b@ep.neon.tech", "isn't complete"),
                         ("postgresql://a:b@[ep.neon.tech/x", "isn't complete"),
                         ("postgresql://a:*******@ep.neon.tech/x", "Show password")):
            with self.subTest(bad), self.assertRaisesRegex(neon.NeonError, why):
                neon.parse(bad)


class DataCase(unittest.TestCase):
    """A throwaway data folder with orders, and a fake for Windows' encryption."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        flip = lambda name, raw: bytes(b ^ 90 for b in raw)
        for p in (patch.multiple(store, **{k: str(self.dir / f) for k, f in FILES.items()}),
                  patch.multiple(credentials, PATH=str(self.dir / "login.bin"), SUPPORTED=True, _dpapi=flip)):
            p.start()
            self.addCleanup(p.stop)
        store.prepare()
        self.fill()

    def fill(self):
        store.save_check([
            {"no": "BOTH", "state": "Signed overseas", "record_time": "2026-12-01 10:00", "card_note": "code 998877",
             "timeline": [step("2026-12-02 10:00:00", "Chinese warehouse receipt", shipment="Z555"),
                          step("2026-12-03 10:00:00", f"Load and send to {SECRET_PLACE} code 998877"),
                          step("2026-12-04 10:00:00", f"Your order: BOTH, box number: Z555 has arrived at {SECRET_PLACE}, "
                                                      "please set the pick-up method. Code 998877")],
             "pickup_notice": {"box": "Z555", "place": SECRET_PLACE, "time": "2026-12-05 10:00:00"}},
            {"no": "ONLYB", "state": "Has been sent overseas", "record_time": "2026-12-01 10:00", "timeline": []},
            {"no": "PLAIN", "state": "Warehousing", "record_time": "2026-12-01 10:00", "timeline": []}])
        store.upsert_order("BOTH", "Lamp", ["TagA", "TagB"])
        store.upsert_order("ONLYB", "Secret gift", ["TagB"])
        store.upsert_order("PLAIN", "Untagged thing", [])
        store.upsert_order("GONE", "Not found", ["TagA"])
        self.ids = {t["name"]: t["id"] for t in store.view()["tags"]}


class ExportTests(DataCase):
    def test_only_listed_fields_leave_the_pc(self):
        store.save_settings(login_failures=2, port=47813, neon={"host": "h"})
        data, items = store.export_data()
        self.assertNotIn("pickup_notice", json.dumps(data))
        self.assertNotIn("card_note", json.dumps(data))
        self.assertEqual(set(data["settings"]), set(store.BACKUP_SETTINGS))
        items = {i["no"]: i for i, _ in items}
        self.assertEqual(set(items), {"BOTH", "ONLYB", "GONE"})
        for i in items.values():
            self.assertEqual(set(i), set(store.SHARED_ITEM) | {"latest", "timeline"})
            for e in i["timeline"] + [i["latest"] or {"time": 0, "event": 0}]:
                self.assertEqual(set(e), {"time", "event"})
        self.assertEqual([e["event"] for e in items["BOTH"]["timeline"]],
                         ["Chinese warehouse receipt", "Load and send to", "Status update"])
        for private in (SECRET_PLACE, "998877", "Z555", "box", "TagA"):
            self.assertNotIn(private, json.dumps(items))

    def test_restore_keeps_a_copy_and_refuses_bad_backups(self):
        data = json.loads(json.dumps(store.export_data()[0]))
        before = {f: (self.dir / f).read_bytes() for f in ("orders.json", "tags.json", "latest.json", "settings.json")}
        bad = [None, {}, dict(data, version=99), dict(data, tags={}), dict(data, orders=[]),
               dict(data, latest={"packages": [{}]}), dict(data, tags={i: {"name": "x", "color": "red;"} for i in data["tags"]})]
        for b in bad:
            with self.subTest(b), self.assertRaises(store.DataError):
                store.import_data(b)
            self.assertEqual({f: (self.dir / f).read_bytes() for f in before}, before)
        store.upsert_order("NEWER", "x", ["TagC"])
        local = (self.dir / "orders.json").read_bytes()
        store.import_data(data)
        self.assertEqual((store.orders(), store.tags()), (data["orders"], data["tags"]))
        self.assertEqual(next(self.dir.glob("before-restore-*/orders.json")).read_bytes(), local)

    def test_crash_during_restore_leaves_usable_data(self):
        data = json.loads(json.dumps(store.export_data()[0]))
        real = store._write_bytes
        for stop_at in range(1, 10):
            store.upsert_order("NEWER", "x", [f"T{stop_at}"])
            n = 0

            def crash(path, raw):
                nonlocal n
                n += 1
                if n == stop_at:
                    raise KeyboardInterrupt
                real(path, raw)
            with patch.object(store, "_write_bytes", crash), self.assertRaises(KeyboardInterrupt):
                store.import_data(data)
            store.prepare()  # raises if an order has lost its tag


class NeonDownTests(DataCase):
    def api(self):
        import main
        api = main.Api()
        done = subprocess.Popen
        fake = lambda *a, **kw: done([sys.executable, "-c", "print('checked')"], stdout=kw["stdout"], text=True)
        with patch.object(main.subprocess, "Popen", fake):
            api.run_check()
            for _ in range(200):
                if not api.check["running"]:
                    break
                neon.time.sleep(0.05)
        self.assertEqual((api.check["ok"], api.check["lines"][-1:]), (True, ["checked"]))
        self.assertEqual(api.save_order("NEW1", "x", ["TagA"]), {"ok": True, "no": "NEW1"})
        self.assertEqual(api.delete_order("NEW1"), {"ok": True})
        return api

    def test_full_database_is_said_plainly(self):
        self.assertIn("is full", neon._explain(neon.pg.DatabaseError({"C": "53100", "M": "project size limit exceeded"})))

    def test_check_and_edits_work_with_neon_down(self):
        credentials.save_secret("neon", DSN)
        store.save_settings(neon={"host": "h", "pending": False})
        with patch.object(neon, "_open", side_effect=OSError("down")) as opened, patch.object(neon.Sync, "DELAY", 0):
            api = self.api()
            api._sync.start()
            for _ in range(100):
                if api._sync.error:
                    break
                neon.time.sleep(0.05)
            self.assertTrue(opened.called)
        self.assertTrue(api._sync.state()["pending"])

    def test_nothing_connected_means_no_network(self):
        with patch.object(neon, "_open") as opened, patch.object(neon.Sync, "DELAY", 0):
            api = self.api()
            api._sync.start()
            neon.time.sleep(0.3)
        opened.assert_not_called()


@pg_local.needs_pg
class DatabaseTests(DataCase):
    @classmethod
    def setUpClass(cls):
        cls.pg = pg_local.Server()
        cls.addClassCleanup(cls.pg.close)

    def setUp(self):
        super().setUp()
        p = patch.object(neon, "_open", self.open)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.wipe)
        self.sync = neon.Sync()

    def open(self, dsn):
        u = neon.urllib.parse.urlsplit(dsn)
        for n in (1, 2, 3):  # now and then Postgres on Windows never answers a login: nothing was asked yet, so try again
            try:
                return neon.pg.Connection(u.username, password=u.password, host="127.0.0.1", port=self.pg.port,
                                          database="postgres", timeout=10)
            except TimeoutError:
                if n == 3:
                    raise

    def wipe(self):
        with contextlib.suppress(neon.NeonError):
            neon.delete_all(DSN)

    def sql(self, q, **kw):
        c = self.open(DSN)
        try:
            return c.run(q, **kw)
        finally:
            c.close()

    def link(self, *tags, all_tags=False, id="L"):
        self.sql("DELETE FROM loda_shares WHERE id = :i", i=id)
        self.sql("INSERT INTO loda_shares (id, all_tags, tags) VALUES (:i, :a, CAST(:t AS text[]))",
                 i=id, a=all_tags, t="{" + ",".join(self.ids[t] for t in tags) + "}")
        return self.sql("SELECT get_share(:i)", i=id)[0][0]

    def test_connect_backup_edit_and_restore_on_another_pc(self):
        self.assertEqual(self.sync.connect(DSN), {"ok": True})
        self.assertNotIn(pg_local.PASSWORD, "".join(p.read_text(errors="replace") for p in self.dir.iterdir() if p.is_file()))
        self.assertNotIn(pg_local.PASSWORD, json.dumps([self.sync.state(), store.settings()]))
        self.assertEqual(self.sync.state()["host"], "ep-test-1.ap-southeast-1.aws.neon.tech")
        store.upsert_order("ADDED", "Later", ["TagA"])
        self.sync.changed()
        self.assertTrue(self.sync.state()["pending"])
        self.sync._wake.clear()
        self.sync.upload()
        self.assertFalse(self.sync.state()["pending"])
        want = store.orders(), store.tags()

        for f in ("orders.json", "tags.json", "latest.json", "settings.json", "neon.secret"):
            (self.dir / f).unlink()
        store.prepare()  # a new PC, with something in it already
        store.upsert_order("LOCAL", "Here first", ["Mine"])
        other = neon.Sync()
        self.assertIn("exists", other.connect(DSN))
        self.assertFalse(other.state()["connected"])  # nothing changed yet, here or online
        self.assertEqual(list(store.orders()), ["LOCAL"])
        self.assertIn("ADDED", neon.read_backup(DSN)["orders"])
        self.assertEqual(other.connect(choice="restore"), {"ok": True})
        self.assertEqual((store.orders(), store.tags()), want)
        self.assertIn("LOCAL", next(self.dir.glob("before-restore-*/orders.json")).read_text())

    def device(self, name):
        """Switch to another device's data folder."""
        folder = self.dir / name
        folder.mkdir(exist_ok=True)
        for k, f in FILES.items():
            setattr(store, k, str(folder / f))
        credentials.PATH = str(folder / "login.bin")
        store.prepare()
        return self.syncs.setdefault(name, neon.Sync())

    def two(self):
        """A PC with the usual orders and a phone that joined it."""
        self.syncs = {}
        self.device("pc")
        self.fill()
        self.device("pc").connect(DSN)
        phone = self.device("phone")
        self.assertIn("exists", phone.connect(DSN))
        phone.connect(choice="combine")

    def on(self, name):
        s = self.device(name)
        s.upload()
        self.assertIsNone(s.error)
        return store.orders(), {t["name"] for t in store.tags().values()}

    def test_two_devices_stay_in_step(self):
        self.two()
        stage = lambda: {i["no"]: i["stage"] for i in store.view()["items"]}
        self.assertEqual(stage()["BOTH"], "ready")  # known here without the message, which stays on the PC
        self.assertNotIn(SECRET_PLACE, json.dumps(neon.read_backup(DSN)["latest"]["packages"][0].get("ready_since")))
        # different things changed on both before either synced
        store.upsert_order("ONLYB", "Phone name", None)
        store.upsert_order("FROMPHONE", "New", ["TagA", "Same"])
        store.delete_order("GONE")
        self.device("pc")
        store.upsert_order("ONLYB", None, ["TagA"])
        store.upsert_order("FROMPC", "New too", ["Same"])
        store.rename_tag(self.ids["TagB"], "Renamed")
        for d in ("phone", "pc", "phone"):
            o, names = self.on(d)
        for d in ("pc", "phone"):
            o, names = self.on(d)
            self.assertEqual((o["ONLYB"]["name"], o["ONLYB"]["tags"]), ("Phone name", [self.ids["TagA"]]), d)
            self.assertLessEqual({"FROMPHONE", "FROMPC"}, set(o))
            self.assertNotIn("GONE", o)
            self.assertEqual(names, {"TagA", "Renamed", "Same"})  # one "Same", made on both
            self.assertEqual(o["FROMPHONE"]["tags"][0], o["FROMPC"]["tags"][0])
            self.assertEqual(len(store.tags()), 3)
            self.assertEqual(stage()["BOTH"], "ready")
        self.device("pc")
        self.assertIn("pickup_notice", next(p for p in store._read(store.LATEST, {})["packages"] if p["no"] == "BOTH"))

    def test_a_device_without_names_takes_the_ones_online(self):
        """The phone signed in to Loda and checked first, so it has the same orders, but no names or tags."""
        self.syncs = {}
        self.device("pc")
        self.fill()
        before = {no: (o["name"], sorted(o["tags"])) for no, o in store.orders().items()}
        tags, packages = store.tags(), [dict(p) for p in store._load(store.LATEST)["packages"]]
        self.assertTrue(any(n for n, _ in before.values()) and any(t for _, t in before.values()))
        self.device("pc").connect(DSN)
        phone = self.device("phone")
        store.save_check(packages)
        self.assertFalse(any(o["name"] or o["tags"] for o in store.orders().values()))
        found = phone.connect(DSN)
        self.assertEqual((found["here"]["named"], found["online"]["named"] > 0), (0, True))
        phone.connect(choice="combine")
        for d in ("phone", "pc", "phone"):
            self.on(d)
            now = {no: (o["name"], sorted(o["tags"])) for no, o in store.orders().items()}
            self.assertEqual({no: now.get(no) for no in before}, before, d)
            self.assertEqual(store.tags(), tags, d)

    def test_the_fuller_side_wins_when_two_names_disagree(self):
        self.syncs = {}
        self.device("pc")
        self.fill()
        self.device("pc").connect(DSN)
        phone = self.device("phone")
        store.upsert_order("BOTH", "Other name", ["TagA", "Phone tag"])
        store.upsert_order("PHONEONLY", "Mine", ["Phone tag"])
        self.assertIn("exists", phone.connect(DSN))
        phone.connect(choice="combine")
        for d in ("phone", "pc"):
            o, names = self.on(d)
            self.assertEqual((o["BOTH"]["name"], o["PHONEONLY"]["name"], "Phone tag" in names), ("Lamp", "Mine", True), d)
            by_id = {i: t["name"] for i, t in store.tags().items()}
            self.assertEqual(sorted(by_id[i] for i in o["BOTH"]["tags"]), ["Phone tag", "TagA", "TagB"], d)

    def test_restoring_on_a_phone_keeps_everything_and_stays_in_step(self):
        self.syncs = {}
        self.device("pc")
        self.fill()
        self.device("pc").connect(DSN)
        before, tags, packages = store.orders(), store.tags(), [dict(p) for p in store._load(store.LATEST)["packages"]]
        phone = self.device("phone")
        store.save_check(packages)
        phone.connect(DSN)
        phone.connect(choice="restore")
        store.save_check(packages)  # the phone's next check
        for d in ("phone", "pc", "phone"):
            self.on(d)
            self.assertEqual((store.orders(), store.tags()), (before, tags), d)
        self.device("phone")
        store.upsert_order("BOTH", "Named on the phone", None)
        for d in ("phone", "pc"):
            self.assertEqual(self.on(d)[0]["BOTH"]["name"], "Named on the phone")

    def test_a_new_order_found_by_both_keeps_the_name_it_got_on_one(self):
        self.two()
        fresh = [dict(p) for p in store._load(store.LATEST)["packages"]] + [{"no": "FRESH", "state": "Has been sent overseas", "record_time": "2026-12-20 10:00", "timeline": []}]
        self.device("pc")
        store.save_check([dict(p) for p in fresh])
        store.upsert_order("FRESH", "Named on the PC", ["TagA"])
        self.on("pc")
        self.device("phone")
        store.save_check([dict(p) for p in fresh])
        for d in ("phone", "pc", "phone"):
            o = self.on(d)[0]
            self.assertEqual((o["FRESH"]["name"], len(o["FRESH"]["tags"])), ("Named on the PC", 1), d)

    def test_same_order_changed_on_both_or_deleted_on_one(self):
        self.two()
        store.upsert_order("BOTH", "From phone", None)
        store.upsert_order("PLAIN", "Still wanted", None)
        self.on("phone")
        self.device("pc")
        store.upsert_order("BOTH", "From PC", None)
        store.delete_order("PLAIN")
        self.on("pc")
        o, _ = self.on("phone")
        self.assertEqual((o["BOTH"]["name"], o["PLAIN"]["name"]), ("From PC", "Still wanted"))

    def test_newest_check_wins_and_failed_syncs_lose_nothing(self):
        self.two()
        with patch.object(store, "datetime", wraps=store.datetime) as d:
            d.now.return_value = neon.datetime(2030, 1, 1)
            store.save_check([{"no": "NEWBOX", "state": "Warehousing", "record_time": "2029-12-01 10:00", "timeline": []}])
        with patch.object(neon, "_write", side_effect=OSError("network gone")):
            self.device("phone").upload()
        self.assertIn("can't be reached", self.device("phone").error)
        self.on("phone")
        o, _ = self.on("pc")
        self.assertIn("NEWBOX", o)
        self.assertEqual(store.checked_at(), "2030-01-01T00:00:00")

    def test_replacing_online_deletes_nothing_on_the_other_device(self):
        self.two()
        self.device("phone").disconnect()
        for no in list(store.orders()):
            store.delete_order(no)
        self.device("phone").connect(DSN)
        self.device("phone").connect(choice="replace")
        self.assertEqual(neon.read_backup(DSN)["orders"], {})
        o, names = self.on("pc")
        self.assertEqual(set(o), {"BOTH", "ONLYB", "PLAIN", "GONE"})
        self.assertLessEqual({"TagA", "TagB"}, names)

    def test_sharing_page_is_known_on_both(self):
        self.two()
        page = {"url": "https://a.vercel.app", "project": "p"}
        self.device("pc")
        store.save_settings(vercel=page)
        self.on("pc"); self.on("phone")
        self.assertEqual(store.settings()["vercel"], page)
        link = neon.add_share(DSN, [self.ids["TagA"]], False)
        self.assertEqual([s["id"] for s in neon.shares(DSN)], [link])
        store.save_settings(vercel=None)
        self.on("phone"); self.on("pc")
        self.assertIsNone(store.settings()["vercel"])

    def test_no_check_when_the_other_device_did_it(self):
        import main
        self.two()
        api = main.Api()
        with patch.object(main.subprocess, "Popen") as started:
            api.run_check(done_since="2020-01-01T00:00:00")
            for _ in range(200):
                if not api.check["running"]:
                    break
                neon.time.sleep(0.05)
        started.assert_not_called()
        self.assertTrue(api.check["ok"])

    def test_replace_overwrites_and_ends_old_links(self):
        self.sync.connect(DSN)
        self.assertTrue(self.link(all_tags=True))
        store.save_settings(neon=None)
        self.assertIn("exists", self.sync.connect(DSN))
        store.upsert_order("MINE", "", ["TagA"])
        self.sync.connect(choice="replace")
        self.assertIn("MINE", neon.read_backup(DSN)["orders"])
        self.assertIsNone(self.sql("SELECT get_share('L')")[0][0])

    def test_disconnect_keeps_or_deletes_only_the_online_copy(self):
        self.sync.connect(DSN)
        local = store.orders(), store.tags()
        self.sync.disconnect()
        self.assertFalse(self.sync.state()["connected"])
        self.assertFalse((self.dir / "neon.secret").exists())
        self.assertTrue(neon.existing(DSN))
        self.sync.connect(DSN)
        self.sync.connect(choice="restore")
        self.sync.disconnect(delete=True)
        self.assertIsNone(neon.existing(DSN))
        self.assertEqual(self.sql("SELECT count(*) FROM pg_tables WHERE tablename LIKE 'loda%'"), [[0]])
        self.assertEqual((store.orders(), store.tags()), local)

    def test_sharing_rules(self):
        self.sync.connect(DSN)
        nos = lambda r: {i["no"]: [t["name"] for t in i["tags"]] for i in r["items"]}
        a = self.link("TagA")
        self.assertEqual(nos(a), {"BOTH": ["TagA"], "GONE": ["TagA"]})
        self.assertNotIn("TagB", json.dumps(a))
        for i in self.ids.values():
            self.assertNotIn(i, json.dumps(a))
        self.assertEqual(set(a), {"updated", "items"})
        self.assertEqual(set(a["items"][0]["tags"][0]), {"name", "color"})
        self.assertEqual(nos(self.link("TagA", "TagB")), {"BOTH": ["TagA", "TagB"], "ONLYB": ["TagB"], "GONE": ["TagA"]})
        everything = self.link(all_tags=True)
        self.assertEqual(set(nos(everything)), {"BOTH", "ONLYB", "GONE"})
        self.assertNotIn("Untagged", json.dumps(everything))
        self.assertIsNone(self.link())  # no tags picked
        self.link("TagA")
        self.sql("UPDATE loda_shares SET revoked = now()")
        for id in ("L", "unknown", "", "' OR 1=1 --", None):
            self.assertIsNone(self.sql("SELECT get_share(:i)", i=id)[0][0])

    def test_renamed_tag_keeps_its_link(self):
        self.sync.connect(DSN)
        self.link("TagA")
        store.rename_tag(self.ids["TagA"], "Renamed")
        self.sync.upload()
        r = self.sql("SELECT get_share('L')")[0][0]
        self.assertEqual({t["name"] for i in r["items"] for t in i["tags"]}, {"Renamed"})

    def test_failed_upload_changes_nothing_and_is_tried_again(self):
        self.sync.connect(DSN)
        store.upsert_order("LATER", "", ["TagA"])

        def half(c, data, items):
            c.run("DELETE FROM public.loda_items")
            raise OSError("network gone")
        with patch.object(neon, "_write", half):
            self.sync.changed()
            self.sync.upload()
        self.assertEqual(self.sync.state()["pending"], True)
        self.assertIn("can't be reached", self.sync.state()["error"])
        self.assertEqual(self.sql("SELECT count(*) FROM loda_items"), [[3]])
        self.sync._wake.clear()
        with patch.object(neon.Sync, "DELAY", 0):
            neon.Sync().start()  # the app starts again
            for _ in range(100):
                if not store.settings()["neon"]["pending"]:
                    break
                neon.time.sleep(0.05)
        self.assertEqual(self.sql("SELECT count(*) FROM loda_items"), [[4]])

    def test_errors_are_plain_and_never_name_the_login(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            with self.assertRaisesRegex(neon.NeonError, "didn't accept that password") as e:
                self.sync.connect(DSN.replace(pg_local.PASSWORD, "MARKER-wrong"))
            self.assertIsNone(e.exception.__cause__)
            self.sync.connect(DSN)
            self.pg.stop()
            try:
                store.upsert_order("X", "", [])
                self.sync.changed()
                self.sync.upload()
            finally:
                self.pg.start()
            self.assertIn("can't be reached", self.sync.state()["error"])
        self.assertNotIn("MARKER", out.getvalue() + str(e.exception) + str(self.sync.state()))

    @unittest.skipUnless(pg_local.shutil.which("openssl"), "needs openssl")
    def test_encryption_is_checked(self):
        real = DatabaseTests.real_open
        good = f"postgresql://owner:{pg_local.PASSWORD}@localhost:{self.pg.port}/postgres"
        with self.assertRaises(neon.ssl.SSLError):  # a server nobody vouches for
            real(good)
        with patch.object(certifi, "where", return_value=self.pg.cert):
            c = real(good)
            self.assertEqual(c.run("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()"), [[True]])
            c.close()
            with self.assertRaises(neon.ssl.SSLError):  # right certificate, wrong name
                real(good.replace("localhost", "127.0.0.1"))


DatabaseTests.real_open = staticmethod(neon._open)

if __name__ == "__main__":
    unittest.main()
