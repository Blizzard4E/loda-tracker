"""ios/Loda Tracker.js together with the PC app, over a real database: what one saves, the other must have.
Needs Node.js, web/node_modules and LODA_PG_BIN; skipped without them."""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading, unittest, urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_vercel
import test_neon
from test_neon import DSN, FILES, neon, pg_local, step, store
import vercel

ROOT = Path(__file__).resolve().parents[1]
READY = bool(pg_local.BIN and shutil.which("node") and (ROOT / "web/node_modules/pg").is_dir())


class Phone:
    def __init__(self, port, api="", sites=""):
        self.dir = tempfile.mkdtemp()
        self.p = subprocess.Popen(["node", str(ROOT / "tests/ios_script.mjs"), self.dir, str(port), api, sites],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")

    def tell(self, do, **q):
        self.p.stdin.write(json.dumps(dict(q, do=do)) + "\n")
        self.p.stdin.flush()

    def answer(self):
        a = json.loads(self.p.stdout.readline())
        assert "crash" not in a, a
        return a

    def __call__(self, do, **q):
        self.tell(do, **q)
        return self.answer()["r"]

    def online(self, name, *args):
        return self("online", name=name, args=args)

    def names(self):
        db = self("load")
        return {no: (o["name"], sorted(db["tags"][t]["name"] for t in o["tags"])) for no, o in db["orders"].items()}

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)
        self.p.stdout.close()
        shutil.rmtree(self.dir, ignore_errors=True)


def pc_names():
    t = store.tags()
    return {no: (o["name"], sorted(t[i]["name"] for i in o["tags"])) for no, o in store.orders().items()}


@unittest.skipUnless(READY, "needs LODA_PG_BIN, Node.js and web/node_modules")
class TogetherTests(test_neon.DataCase):
    @classmethod
    def setUpClass(cls):
        cls.pg = pg_local.Server()
        cls.addClassCleanup(cls.pg.close)

    def setUp(self):
        super().setUp()
        import pg8000.native
        def local(dsn):
            u = urllib.parse.urlsplit(dsn)
            return pg8000.native.Connection(u.username, password=u.password, host="localhost", port=self.pg.port, database="postgres")
        p = patch.object(neon, "_open", local)
        p.start()
        self.addCleanup(p.stop)
        with neon._tx(DSN) as c:
            if c.run("SELECT to_regclass('public.loda_backup') IS NOT NULL")[0][0]:
                gone = True
            else:
                gone = False
        if gone:
            neon.delete_all(DSN)

    def phone(self, *more):
        p = Phone(self.pg.port, *more)
        self.addCleanup(p.close)
        return p

    def pc_online(self):
        neon.set_up(DSN, replace=True)

    def pc_sync(self):
        return neon.sync(DSN)

    def join(self, p, choice="combine"):
        r = p.online("neon_connect", DSN)
        self.assertIn("exists", r)
        self.assertEqual(p.online("neon_connect", None, choice), {"ok": True})

    def test_same_rules_as_the_pc(self):
        """The same two sides put together by store.py and core.js: the same result."""
        self.pc_online()
        there = neon.read_backup(DSN)
        mine = {"orders": {"BOTH": {"name": "My own name", "tags": ["x1", "x2"], "added": "2026-01-01T00:00:00"}, "MINE": {"name": "", "tags": [], "added": "2026-01-01T00:00:00"}},
                "tags": {"x1": {"name": next(iter(there["tags"].values()))["name"], "color": "#112233"}, "x2": {"name": "Only here", "color": "#445566"}}}
        p = self.phone()
        p("put", db=mine)
        self.join(p)
        store._write(store.ORDERS, mine["orders"]); store._write_tags(mine["tags"]); store.forget_synced()
        store.merge_online(there)
        db = p("load")
        self.assertEqual(db["orders"], store.orders())
        self.assertEqual(db["tags"], store.tags())
        self.assertEqual(db["latest"]["checked_at"], store._load(store.LATEST)["checked_at"])

    def test_changes_go_both_ways(self):
        self.pc_online()
        p = self.phone()
        self.join(p)
        self.assertEqual(p.names(), pc_names())
        p("save", no="BOTH", name="Named on the phone", tags=["Phone tag"])
        p("save", no="NEW1", name="Added on the phone", tags=[])
        store.upsert_order("PC1", "Added on the PC", ["PC tag"])
        self.assertTrue(p("sync"))
        self.assertTrue(self.pc_sync())
        self.assertTrue(p("sync"))
        self.assertEqual(p.names(), pc_names())
        self.assertEqual(pc_names()["BOTH"], ("Named on the phone", ["Phone tag"]))
        self.assertIn("PC1", p.names())
        # deleting, each way
        p("remove", no="NEW1"); store.delete_order("PC1")
        p("sync"); self.pc_sync(); p("sync")
        self.assertEqual(p.names(), pc_names())
        self.assertFalse({"NEW1", "PC1"} & p.names().keys())
        # with nothing new, nothing is written
        p("asked"); p("sync")
        self.assertEqual(len(p("asked")), 1)

    def test_a_check_reaches_the_pc_without_the_pickup_place(self):
        self.pc_online()
        p = self.phone()
        self.join(p)
        p("check", packages=[{"no": "FROMPHONE", "state": "Has been sent overseas", "record_time": "2026-12-01 10:00",
                              "timeline": [step("2026-12-02 10:00:00", "Chinese warehouse receipt")]}])
        db = p("load")
        db["latest"]["packages"][0]["pickup_notice"] = {"box": "ZMARKERBOX", "place": "MARKERPLACE", "time": "2026-12-05 10:00:00"}
        db["latest"]["checked_at"] = "2099-01-01T00:00:00"
        p("put", db={"latest": db["latest"]})
        p("sync")
        self.assertNotIn("MARKER", json.dumps(neon.read_backup(DSN)))
        self.pc_sync()
        item = next(i for i in store.view()["items"] if i["no"] == "FROMPHONE")
        self.assertEqual((item["stage"], item["ready_since"]), ("ready", "2026-12-05 10:00:00"))

    def test_what_is_shared_is_the_same(self):
        self.pc_online()
        p = self.phone()
        self.join(p, "restore")
        mine = {i["no"]: [i["item"], sorted(i["tags"])] for i in p("shared")}
        self.assertTrue(mine)
        self.assertEqual(mine, {i["no"]: [json.loads(json.dumps(i)), sorted(t)] for i, t in store.shared_items()})

    def test_the_other_device_saves_in_between(self):
        """The phone has read, the PC saves, then the phone writes: the phone must look again."""
        self.pc_online()
        p = self.phone()
        self.join(p)
        p("save", no="BOTH", name="From the phone", tags=[])
        p("meanwhile")
        p.tell("sync")
        self.assertEqual(p.answer(), {"meanwhile": True})
        store.upsert_order("INBETWEEN", "From the PC", ["Quick"])
        self.pc_sync()
        p.tell("go")
        self.assertEqual(p.answer(), {"r": True})
        self.pc_sync()
        self.assertEqual(p.names(), pc_names())
        self.assertEqual(p.names()["INBETWEEN"], ("From the PC", ["Quick"]))
        self.assertEqual(p.names()["BOTH"][0], "From the phone")

    def test_two_phones_at_once(self):
        self.pc_online()
        a, b = self.phone(), self.phone()
        self.join(a); self.join(b)
        for n in range(4):
            a("save", no=f"A{n}", name=f"a{n}", tags=["A"]); b("save", no=f"B{n}", name=f"b{n}", tags=["B"])
            a.tell("sync"); b.tell("sync")
            a.answer(); b.answer()
        a("sync"); b("sync"); a("sync"); self.pc_sync()
        self.assertEqual(a.names(), b.names())
        self.assertEqual(a.names(), pc_names())
        self.assertLessEqual({f"{x}{n}" for x in "AB" for n in range(4)}, a.names().keys())

    def test_offline_and_wrong_logins(self):
        self.pc_online()
        p = self.phone()
        self.join(p)
        p("offline", on=True)
        p("save", no="LATER", name="Made offline", tags=[])
        self.assertFalse(p("sync"))
        self.assertIn("can't be reached", p("load")["neon"]["error"])
        self.assertNotIn(pg_local.PASSWORD, json.dumps([p("load"), p("report")]))
        p("offline", on=False)
        self.assertTrue(p("sync"))
        self.assertIsNone(p("load")["neon"]["error"])
        self.pc_sync()
        self.assertEqual(pc_names()["LATER"][0], "Made offline")
        q = self.phone()
        self.assertIn("didn't accept", q.online("neon_connect", DSN.replace(pg_local.PASSWORD, "wrong"))["error"])
        self.assertIn("isn't from Neon", q("dsn", text="postgresql://a:b@evil.com/x.neon.tech")["error"])
        self.assertEqual(q("dsn", text=f"psql '{DSN.replace('-1.ap', '-1-pooler.ap')}?sslmode=require'"), DSN)
        self.assertFalse(q("connected"))

    def test_first_device_replace_and_delete(self):
        p = self.phone()
        p("save", no="FIRST", name="Only on the phone", tags=["T"])
        self.assertEqual(p.online("neon_connect", DSN), {"ok": True})
        store.forget_synced()
        neon.sync(DSN)
        self.assertEqual(pc_names()["FIRST"], ("Only on the phone", ["T"]))
        q = self.phone()
        q("save", no="FRESH", name="Fresh", tags=[])
        self.join(q, "replace")
        self.assertEqual(list(neon.read_backup(DSN)["orders"]), ["FRESH"])
        self.pc_sync()
        self.assertIn("FIRST", pc_names(), "a replaced copy must not delete anything here")
        self.assertEqual(q.online("neon_disconnect", True), {"ok": True})
        self.assertIsNone(neon.existing(DSN))
        self.assertIn("backup is gone", (p("sync"), p("load")["neon"]["error"])[1])

    def test_sharing_page(self):
        fake = fake_vercel.FakeVercel(self.pg)
        self.addCleanup(fake.close)

        class Visit(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                r = fake.visit(urllib.parse.unquote(self.path.split("?", 1)[1]))
                self.send_response(r.status_code)
                for k in ("Content-Security-Policy", "Content-Type"):
                    if k in r.headers: self.send_header(k, r.headers[k])
                self.end_headers()
                self.wfile.write(r.content)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Visit)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        self.pc_online()
        p = self.phone(fake.api, f"http://127.0.0.1:{server.server_port}/")
        self.join(p)
        self.assertEqual(p("version"), vercel.page_version())
        self.assertIn("isn't a Vercel token", p.online("vercel_connect", "x")["error"])
        self.assertIn("didn't accept that token", p.online("vercel_connect", "wrong" * 6)["error"])
        self.assertEqual(p.online("vercel_connect", fake_vercel.TOKEN), {"ok": True})
        project = fake.projects["prj_1"]
        sent = {k: v.replace(b"\r", b"") for k, v in project["files"].items()}
        pc = {f["file"]: __import__("base64").b64decode(f["data"]).replace(b"\r", b"") for f in vercel.files(neon.host_of(DSN))}
        self.assertEqual(sent.keys(), pc.keys())
        self.assertEqual({k: v for k, v in sent.items() if k != "vercel.json"}, {k: v for k, v in pc.items() if k != "vercel.json"})
        self.assertEqual(json.loads(sent["vercel.json"]), json.loads(pc["vercel.json"]))
        v = p("load")["vercel"]
        self.pc_sync()
        self.assertEqual(store.settings()["vercel"], v)
        # a link made on the phone opens, shows only its tag, and stops
        tag = next(i for i, t in store.tags().items() if any(i in o["tags"] for o in store.orders().values()))
        link = p.online("add_share", [tag], False)["id"]
        self.assertRegex(link, r"^[\w-]{32}$")
        self.assertEqual([s["id"] for s in p.online("list_shares")["shares"]], [s["id"] for s in neon.shares(DSN)])
        shown = fake.visit(f"{v['url']}/api/share?id={link}").json()
        self.assertEqual({i["no"] for i in shown["items"]}, {no for no, o in store.orders().items() if tag in o["tags"]})
        self.assertEqual({t["name"] for i in shown["items"] for t in i["tags"]}, {store.tags()[tag]["name"]})
        self.assertEqual(p.online("vercel_update", fake_vercel.TOKEN), {"ok": True})
        self.assertTrue(fake.visit(f"{v['url']}/api/share?id={link}").json())
        p.online("end_share", link)
        self.assertIsNone(fake.visit(f"{v['url']}/api/share?id={link}").json())
        # off: links stop, on the PC too; then the page that is still there can be used again
        self.assertEqual(p.online("vercel_disconnect", None), {"ok": True})
        self.pc_sync()
        self.assertIsNone(store.settings()["vercel"])
        again = p.online("vercel_connect", fake_vercel.TOKEN)
        self.assertEqual([x["project"] for x in again["pages"]], ["prj_1"])
        self.assertEqual(p.online("vercel_connect", "", "prj_1"), {"ok": True})
        self.assertEqual(p("load")["vercel"]["url"], v["url"])
        fake.fail = {"POST /v13/deployments": 402}
        p.online("vercel_disconnect", fake_vercel.TOKEN)
        self.assertEqual(fake.projects, {})
        self.assertIn("limit", p.online("vercel_connect", fake_vercel.TOKEN)["error"])
        self.assertEqual(fake.projects, {}, "a failed setup leaves no project")
        self.assertIsNone(p("load")["vercel"])
        self.assertNotIn(fake_vercel.TOKEN, "".join(f.read_text("utf-8") for f in Path(p.dir).rglob("*.json")))


if __name__ == "__main__":
    unittest.main()
