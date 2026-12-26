import contextlib
import io
import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_neon
from test_neon import DSN, credentials, neon, pg_local, store
import fake_vercel
import main
import vercel
from fake_vercel import TOKEN


class SetUpTests(test_neon.DataCase):
    """Without a database: every step that can fail, and that nothing is left behind."""
    def setUp(self):
        super().setUp()
        self.fake = fake_vercel.FakeVercel()
        self.addCleanup(self.fake.close)
        self.log = []
        note = lambda name, value=None: lambda *a: self.log.append(name) or value
        for p in (patch.object(vercel, "API", self.fake.api), patch.object(vercel, "_visit", self.fake.visit),
                  patch.object(vercel.time, "sleep"), patch.object(vercel, "BUILD_LIMIT", 0.2),
                  patch.object(vercel, "_until", lambda test, s: any(test() for _ in range(3))),
                  patch.multiple(neon, allow_page=note("allow", "postgresql://loda_reader:MARKERpw@h/db"),
                                 stop_sharing=note("stop"), add_share=note("add", "L" * 32), end_share=note("end"))):
            p.start()
            self.addCleanup(p.stop)

    def test_success(self):
        r = vercel.set_up(f" {TOKEN}\n", DSN)
        project = self.fake.projects["prj_1"]
        self.assertEqual(r, {"url": f"https://{project['name']}.vercel.app", "project": "prj_1", "team": "team_1", "page": vercel.page_version()})
        env = project["env"]["LODA_READER_URL"]
        self.assertEqual((env["type"], env["target"]), ("sensitive", ["production"]))
        self.assertEqual(self.log, ["allow", "add", "end"])
        self.assertEqual(set(project["files"]), {str(p.relative_to(vercel.WEB)).replace("\\", "/")
                                                 for p in Path(vercel.WEB).rglob("*") if p.is_file()})
        self.assertEqual(json.loads(project["files"]["vercel.json"])["regions"], ["sin1"])
        sent = json.dumps([c for c in self.fake.calls if not c[1].endswith("/env")])
        self.assertNotIn("MARKERpw", sent)
        for raw in project["files"].values():
            self.assertNotIn(b"MARKER", raw)

    def test_a_login_wall_is_taken_down_for_this_project_only_if_needed(self):
        vercel.set_up(TOKEN, DSN)
        self.assertTrue(self.fake.projects["prj_1"]["ssoProtection"])
        self.fake.login_wall = 1
        vercel.set_up(TOKEN, DSN)
        self.assertIsNone(self.fake.projects["prj_2"]["ssoProtection"])

    def test_every_failure_is_undone_and_plain(self):
        for change, why in (({"fail": {"POST /v10/projects": 500}}, "refused"),
                            ({"fail": {"POST /v13/deployments": 402}}, "limit"),
                            ({"fail": {"GET /v13/deployments": 500}}, "refused"),
                            ({"fail": {"GET /v9/projects": 500}}, "refused"),
                            ({"state": "ERROR"}, "couldn't put the page online"), ({"state": "BUILDING"}, "couldn't put"),
                            ({"store_as": "encrypted"}, "as a secret"), ({"login_wall": 2}, "without a Vercel login")):
            with self.subTest(change), patch.multiple(self.fake, **change):
                self.log.clear()
                with self.assertRaisesRegex(vercel.VercelError, why) as e:
                    vercel.set_up(TOKEN, DSN)
                self.assertNotIn("MARKER", str(e.exception))
                self.assertEqual(self.fake.projects, {})
                self.assertIn("stop", self.log)

    def old_page(self, name="loda-share-0a1b2c", key="LODA_READER_URL"):
        project = f"prj_{len(self.fake.projects) + 1}"
        self.fake.projects[project] = {"name": name, "ssoProtection": None, "env": {key: {"type": "sensitive", "value": "old"}}}
        return project

    def test_only_pages_made_by_this_app_are_found(self):
        self.assertEqual(vercel.find_pages(TOKEN), [])
        ours = self.old_page()
        self.old_page(name="loda-share-my-own-site")
        self.old_page(name="my-loda-share-0a1b2c")
        self.old_page(name="loda-share-ffffff", key="SOMETHING_ELSE")
        self.assertEqual(vercel.find_pages(TOKEN), [
            {"project": ours, "name": "loda-share-0a1b2c", "url": "https://loda-share-0a1b2c.vercel.app"}])
        self.assertEqual({c[0] for c in self.fake.calls}, {"GET"})  # looking changes nothing

    def test_reuse_keeps_the_project_and_gives_it_a_new_login(self):
        ours = self.old_page()
        r = vercel.set_up(TOKEN, DSN, ours)
        self.assertEqual(r, {"url": "https://loda-share-0a1b2c.vercel.app", "project": ours, "team": "team_1", "page": vercel.page_version()})
        self.assertEqual(list(self.fake.projects), [ours])
        self.assertIn("MARKERpw", self.fake.projects[ours]["env"]["LODA_READER_URL"]["value"])
        self.assertIn("index.html", self.fake.projects[ours]["files"])

    def test_a_reused_project_is_never_deleted(self):
        ours = self.old_page()
        with patch.object(self.fake, "state", "ERROR"), self.assertRaises(vercel.VercelError):
            vercel.set_up(TOKEN, DSN, ours)
        self.assertEqual(list(self.fake.projects), [ours])
        self.assertIn("stop", self.log)

    def test_a_project_that_is_not_ours_is_refused(self):
        other = self.old_page(name="my-website")
        for project in (other, "prj_gone"):
            with self.assertRaisesRegex(vercel.VercelError, "no longer"):
                vercel.set_up(TOKEN, DSN, project)
        self.assertEqual(self.log, [])
        self.assertEqual({c[0] for c in self.fake.calls}, {"GET"})

    def test_updating_changes_only_the_page(self):
        saved = dict(vercel.set_up(TOKEN, DSN), page="old")
        project = self.fake.projects["prj_1"]
        env, project["files"] = json.dumps(project["env"]), {}
        self.log.clear(); self.fake.calls.clear()
        self.assertEqual(vercel.update_page(TOKEN, saved, DSN), dict(saved, page=vercel.page_version()))
        self.assertIn("index.html", project["files"])
        self.assertEqual((json.dumps(project["env"]), self.log), (env, []))  # same login, links untouched
        self.assertEqual({c[0] for c in self.fake.calls}, {"GET", "POST"})
        with patch.object(self.fake, "state", "ERROR"), self.assertRaisesRegex(vercel.VercelError, "couldn't put"):
            vercel.update_page(TOKEN, saved, DSN)
        self.assertEqual((list(self.fake.projects), self.log), (["prj_1"], []))
        with self.assertRaisesRegex(vercel.VercelError, "isn't in this Vercel account"):
            vercel.update_page(TOKEN, dict(saved, project="prj_other"), DSN)

    def test_bad_tokens(self):
        for token, why in (("", "isn't a Vercel token"), (None, "isn't a"), ("has spaces in the middle of it", "isn't a"),
                           ("https://vercel.com/account/tokens", "isn't a"), ("x" * 24, "didn't accept")):
            with self.subTest(token), self.assertRaisesRegex(vercel.VercelError, why):
                vercel.set_up(token, DSN)
        self.assertEqual((self.fake.projects, self.log), ({}, []))
        with patch.object(vercel, "API", "http://127.0.0.1:1"), self.assertRaisesRegex(vercel.VercelError, "can't be reached"):
            vercel.set_up(TOKEN, DSN)


@pg_local.needs_pg
@unittest.skipUnless(shutil.which("node") and shutil.which("openssl"), "needs node and openssl")
class WholePathTests(test_neon.DataCase):
    """The app's own functions, a real Postgres and the real page. Only Vercel is pretend."""
    setUpClass = classmethod(test_neon.DatabaseTests.setUpClass.__func__)
    open, sql, wipe = test_neon.DatabaseTests.open, test_neon.DatabaseTests.sql, test_neon.DatabaseTests.wipe

    def setUp(self):
        super().setUp()
        self.fake = fake_vercel.FakeVercel(self.pg)
        self.addCleanup(self.fake.close)
        self.out = io.StringIO()
        for p in (patch.object(neon, "_open", self.open), patch.object(vercel, "API", self.fake.api),
                  patch.object(vercel, "_visit", self.fake.visit),
                  contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out)):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.addCleanup(self.wipe)  # first to run, while the patches are still there
        self.api = main.Api()

    def seen(self, link):
        r = self.fake.visit(f"{store.settings()['vercel']['url']}/api/share?id={link}").json()
        return r and {i["no"]: [t["name"] for t in i["tags"]] for i in r["items"]}

    def test_share_rename_turn_off_disconnect(self):
        api = self.api
        self.assertIn("error", api.vercel_connect(TOKEN))  # Neon first
        self.assertEqual(self.fake.calls, [])
        self.assertIn("error", api.add_share([], True))
        self.assertEqual(api.neon_connect(DSN), {"ok": True})
        self.assertEqual(api.vercel_connect(TOKEN), {"ok": True})
        self.assertEqual(api.list_shares(), {"shares": []})  # the trial link is gone
        a = api.add_share([self.ids["TagA"]])["id"]
        every = api.add_share([], True)["id"]
        self.assertEqual(self.seen(a), {"BOTH": ["TagA"], "GONE": ["TagA"]})
        self.assertEqual(set(self.seen(every)), {"BOTH", "ONLYB", "GONE"})
        api.rename_tag(self.ids["TagA"], "Renamed")
        api._sync.upload()
        self.assertEqual(self.seen(a), {"BOTH": ["Renamed"], "GONE": ["Renamed"]})
        for bad in (([], False), ([], "yes"), ([self.ids["TagA"]], True)):
            self.assertIn("error", api.add_share(*bad))
        self.assertEqual(api.end_share(a), {"ok": True})
        self.assertIsNone(self.seen(a))
        self.assertTrue(self.seen(every))

        url = store.settings()["vercel"]["url"]
        state = json.dumps(api.get_view())
        files = "".join(p.read_text(errors="replace") for p in self.dir.rglob("*") if p.is_file())
        reader = self.fake.projects["prj_1"]["env"]["LODA_READER_URL"]["value"].split(":")[2].split("@")[0]
        for secret in (TOKEN, reader, pg_local.PASSWORD):
            self.assertNotIn(secret, state + files + self.out.getvalue())

        self.assertEqual(api.vercel_disconnect(), {"ok": True})
        self.assertEqual(self.fake.visit(f"{url}/api/share?id={every}").json(), None)
        self.assertTrue(api.connectors_state()["neon"]["connected"])
        self.assertFalse(api.connectors_state()["vercel"]["connected"])
        self.assertIn("prj_1", self.fake.projects)

    def test_disconnect_can_delete_the_project_and_says_if_not(self):
        self.api.neon_connect(DSN)
        self.api.vercel_connect(TOKEN)
        r = self.api.vercel_disconnect("y" * 24)
        self.assertIn("wasn't deleted", r["note"])
        self.assertFalse(self.api.connectors_state()["vercel"]["connected"])
        self.fake.projects.clear()
        self.api.vercel_connect(TOKEN)
        self.assertEqual(self.api.vercel_disconnect(TOKEN), {"ok": True})
        self.assertEqual(self.fake.projects, {})

    def test_connecting_again_asks_and_can_use_the_old_page(self):
        self.api.neon_connect(DSN)
        self.api.vercel_connect(TOKEN)
        url = store.settings()["vercel"]["url"]
        self.api.vercel_disconnect()
        r = self.api.vercel_connect(TOKEN)
        self.assertEqual([p["project"] for p in r["pages"]], ["prj_1"])
        self.assertFalse(self.api.connectors_state()["vercel"]["connected"])  # only asked so far
        self.assertEqual(self.api.vercel_connect(TOKEN, "prj_1"), {"ok": True})
        self.assertEqual((store.settings()["vercel"]["url"], list(self.fake.projects)), (url, ["prj_1"]))
        self.assertTrue(self.seen(self.api.add_share([], True)["id"]))
        self.api.vercel_disconnect()
        self.assertEqual(self.api.vercel_connect(TOKEN, "new"), {"ok": True})
        self.assertEqual(set(self.fake.projects), {"prj_1", "prj_2"})

    def test_links_keep_working_after_updating_the_page(self):
        self.api.neon_connect(DSN)
        self.assertIn("error", self.api.vercel_update(TOKEN))
        self.api.vercel_connect(TOKEN)
        self.assertFalse(self.api.connectors_state()["vercel"]["outdated"])
        every = self.api.add_share([], True)["id"]
        store.save_settings(vercel={k: v for k, v in store.settings()["vercel"].items() if k != "page"})  # saved by an older app
        self.assertTrue(self.api.connectors_state()["vercel"]["outdated"])
        self.assertIn("error", self.api.vercel_update("y" * 24))
        self.assertTrue(self.api.connectors_state()["vercel"]["outdated"])
        self.assertEqual(self.api.vercel_update(TOKEN), {"ok": True})
        self.assertFalse(self.api.connectors_state()["vercel"]["outdated"])
        self.assertEqual(set(self.seen(every)), {"BOTH", "ONLYB", "GONE"})

    def test_disconnecting_neon_ends_sharing(self):
        self.api.neon_connect(DSN)
        self.api.vercel_connect(TOKEN)
        every, url = self.api.add_share([], True)["id"], store.settings()["vercel"]["url"]
        with patch.object(neon, "_open", side_effect=OSError):  # offline: links would live on, so don't pretend
            self.assertIn("error", self.api.neon_disconnect())
            self.assertIn("error", self.api.vercel_disconnect())
        self.assertTrue(self.api.connectors_state()["vercel"]["connected"])
        self.assertEqual(self.api.neon_disconnect(), {"ok": True})
        self.assertIsNone(self.fake.visit(f"{url}/api/share?id={every}").json())
        self.assertFalse(self.api.connectors_state()["vercel"]["connected"])
        self.assertIsNone(neon.read_backup(DSN)["settings"].get("vercel"))

    def test_links_live_on_after_restoring_on_a_new_pc(self):
        self.api.neon_connect(DSN)
        self.api.vercel_connect(TOKEN)
        a = self.api.add_share([self.ids["TagA"]])["id"]
        self.api._sync.upload()
        for f in ("orders.json", "tags.json", "latest.json", "settings.json", "neon.secret"):
            (self.dir / f).unlink()
        store.prepare()
        new = main.Api()
        self.assertIn("exists", new.neon_connect(DSN))
        self.assertEqual(new.neon_connect(None, "restore"), {"ok": True})
        self.assertTrue(new.connectors_state()["vercel"]["connected"])
        self.assertEqual([s["id"] for s in new.list_shares()["shares"]], [a])
        new.rename_tag(self.ids["TagA"], "Still me")
        new._sync.upload()
        self.assertEqual(self.seen(a), {"BOTH": ["Still me"], "GONE": ["Still me"]})


if __name__ == "__main__":
    unittest.main()
