"""The sharing page: the built page and its function, run by web/test/serve.mjs against a local Postgres."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_neon
from test_neon import DSN, neon, pg_local, store

WEB = Path(__file__).resolve().parents[1] / "web"


class PageFileTests(unittest.TestCase):
    def test_nothing_from_elsewhere_and_no_inline_script(self):
        html = (WEB / "dist" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=\"/)", html) + re.findall(r"<style|\son\w+=|https?://", html), [])
        self.assertNotRegex((WEB / "dist" / "assets" / "app.css").read_text(encoding="utf-8"), r"url\(|@import")
        self.assertIn("noindex", html)
        page = "".join(p.read_text(encoding="utf-8") for p in (WEB / "dist").rglob("*") if p.is_file() and "api" not in p.parts)
        for word in ("LODA_READER_URL", "loda_reader", "postgres", "neon.tech"):
            self.assertNotIn(word, page)




@pg_local.needs_pg
class ReaderTests(test_neon.DataCase):
    setUpClass = classmethod(test_neon.DatabaseTests.setUpClass.__func__)
    open, sql, wipe = test_neon.DatabaseTests.open, test_neon.DatabaseTests.sql, test_neon.DatabaseTests.wipe

    def setUp(self):
        super().setUp()
        p = test_neon.patch.object(neon, "_open", self.open)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.wipe)
        self.sync = neon.Sync()
        self.sync.connect(DSN)
        self.reader = neon.allow_page(DSN)

    def test_login_can_run_get_share_and_nothing_else(self):
        self.assertRegex(self.reader, r"^postgresql://loda_reader:[\w-]{43}@ep-test-1-pooler\.ap-southeast-1\.aws\.neon\.tech/postgres\?sslmode=verify-full$")
        self.assertNotIn(pg_local.PASSWORD, self.reader)
        link = neon.add_share(DSN, [self.ids["TagA"]], False)
        c = self.open(self.reader)
        self.addCleanup(c.close)
        self.assertEqual(c.run("SELECT current_user"), [["loda_reader"]])
        self.assertTrue(c.run("SELECT public.get_share(:i)", i=link)[0][0]["items"])
        for q in ("SELECT * FROM loda_backup", "SELECT * FROM loda_items", "SELECT id FROM loda_shares",
                  "SELECT count(*) FROM loda_shares", "INSERT INTO loda_shares (id, all_tags) VALUES ('x', true)",
                  "UPDATE loda_shares SET all_tags = true", "DELETE FROM loda_items", "TRUNCATE loda_backup",
                  "CREATE TABLE x (i int)", "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql AS 'SELECT 1'",
                  "DROP FUNCTION public.get_share(text)", "CREATE ROLE y", "SET ROLE owner",
                  "CREATE OR REPLACE FUNCTION public.get_share(link text) RETURNS jsonb LANGUAGE sql AS 'SELECT NULL::jsonb'"):
            with self.subTest(q), self.assertRaises(neon.pg.DatabaseError) as e:
                c.run(q)
            self.assertIn(e.exception.args[0]["C"], ("42501", "0LP01"))

    def test_another_login_cannot_run_get_share(self):
        self.sql("CREATE ROLE stranger LOGIN PASSWORD 'x'")
        self.addCleanup(self.sql, "DROP ROLE stranger")
        c = self.open("postgresql://stranger:x@h/postgres")
        self.addCleanup(c.close)
        with self.assertRaises(neon.pg.DatabaseError) as e:
            c.run("SELECT public.get_share('x')")
        self.assertEqual(e.exception.args[0]["C"], "42501")

    def test_links(self):
        one = neon.add_share(DSN, [self.ids["TagA"], self.ids["TagB"]], False)
        every = neon.add_share(DSN, [], True)
        self.assertRegex(one, r"^[\w-]{32}$")
        self.assertEqual({s["id"]: (s["all_tags"], s["tags"]) for s in neon.shares(DSN)},
                         {one: (False, sorted([self.ids["TagA"], self.ids["TagB"]])), every: (True, [])})
        for tags, everything in (([], False), (None, False), ([self.ids["TagA"]], True), (["nope"], False)):
            with self.subTest(tags), self.assertRaises(neon.NeonError):
                neon.add_share(DSN, tags, everything)
        neon.end_share(DSN, one)
        self.assertEqual([s["id"] for s in neon.shares(DSN)], [every])
        self.assertIsNone(self.sql("SELECT get_share(:i)", i=one)[0][0])

    def test_stopping_locks_the_page_out_at_once(self):
        link = neon.add_share(DSN, [], True)
        c = self.open(self.reader)
        self.addCleanup(c.close)
        neon.stop_sharing(DSN)
        with self.assertRaises(neon.pg.DatabaseError):  # even a connection that was already open
            c.run("SELECT public.get_share(:i)", i=link)
        with self.assertRaises(neon.pg.DatabaseError):
            self.open(self.reader)
        self.assertEqual(neon.shares(DSN), [])
        self.assertTrue(neon.existing(DSN))
        self.assertTrue(self.open(neon.allow_page(DSN)).run("SELECT 1"))  # can be set up again

    @unittest.skipUnless(shutil.which("node") and shutil.which("openssl"), "needs node and openssl")
    def test_page_and_function_never_show_the_login(self):
        link = neon.add_share(DSN, [self.ids["TagA"]], False)
        self.sql("ALTER ROLE loda_reader PASSWORD 'MARKERpw'")
        url = f"postgresql://loda_reader:MARKERpw@localhost:{self.pg.port}/postgres?sslmode=verify-full"

        def ask(path, env_url=url, method="GET", ca=self.pg.cert):
            env = dict(os.environ, LODA_READER_URL=env_url, NODE_EXTRA_CA_CERTS=ca)
            p = subprocess.Popen(["node", str(WEB / "test" / "serve.mjs")], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            try:
                base = p.stdout.readline().strip()
                with urllib.request.urlopen(urllib.request.Request(base + path, method=method), timeout=20) as r:
                    answer = r.status, r.read().decode(), dict(r.headers)
            finally:
                p.terminate()
                logs = "".join(p.communicate())
            self.assertEqual(logs, "")
            self.assertNotRegex(answer[1] + str(answer[2]), r"MARKER|loda_reader|localhost|postgres")
            return answer

        status, body, headers = ask(f"/api/share?id={link}")
        self.assertEqual({i["no"] for i in json.loads(body)["items"]}, {"BOTH", "GONE"})
        self.assertNotRegex(body, "TagB|Secret gift|Untagged|998877|CCV")
        self.assertEqual(headers["Cache-Control"], "no-store")
        neutral = []
        for path, kw in ((f"/api/share?id={'x' * 32}", {}), ("/api/share", {}), ("/api/share?id=%27%20OR%201%3D1", {}),
                         (f"/api/share?id={link}", {"method": "POST"}),
                         (f"/api/share?id={link}", {"env_url": url.replace("MARKERpw", "MARKERwrong")}),
                         (f"/api/share?id={link}", {"env_url": "MARKER not an address"}),
                         (f"/api/share?id={link}", {"env_url": url.replace(str(self.pg.port), "1")}),
                         (f"/api/share?id={link}", {"ca": ""})):  # a server nobody vouches for
            with self.subTest(path, **kw):
                s, b, h = ask(path, **kw)
                h.pop("Date")
                neutral.append((s, b, h))
        self.assertEqual({(s, b) for s, b, _ in neutral}, {(200, "null")})
        self.assertTrue(all(h == neutral[0][2] for _, _, h in neutral))
        status, body, headers = ask(f"/s/{link}")
        self.assertIn("<title>Shared orders</title>", body)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")


if __name__ == "__main__":
    unittest.main()
