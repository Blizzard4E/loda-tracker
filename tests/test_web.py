"""The Loda script and the check runner, in a real browser on a fake Loda site with made-up data.

Windows uses the app's own hidden WebView2. Elsewhere set LODA_CHROME (see chrome.py), or they are skipped."""
import http.server, json, os, re, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[0] / "app"), str(HERE)]
import engine
import lodaweb
import store

WIN = sys.platform == "win32"
SECRET = "eyJTOKENTOKENTOKENTOKENTOKENTOKENTOKENTOKENTOKENTOKEN"
USER, PASSWORD = "010000001", "made-up-password"
STEPS = [("Chinese warehouse receipt", "Test City"), ("QC inspection and storage", ""), ("Sent to overseas warehouse", "Test City"),
         ("Customs release", ":\n\rTest Shop")]


def package(n, state="Has been sent overseas"):
    return {"ExpressNo": f"TEST{n:04d}", "TransportPackageStatus": state, "ModifiedOn": f"2025-03-{n:02d}T09:30:45.123", "ReceiverName": "x"}


def trace(no):
    steps = [{"Sort": i, "OperationTime": f"2025-03-1{i}T08:00:0{i}.55", "NodeTypeName": e, "WarehouseName": w, "BoxSerialNo": "Z1234567",
              "FreightName": "Land Transportation", "Description": e + ("Z1234567Land Transportation" if i == 2 else no)} for i, (e, w) in enumerate(STEPS)]
    return steps[::-1]  # out of order on purpose


class Site(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, **kw):
        super().__init__(("127.0.0.1", 0), Handler)
        self.pressed, self.mode, self.delay, self.expired = [], {}, 0, False
        self.packages = [package(n) for n in range(1, 9)]
        self.packages[1]["TransportPackageStatus"] = "Waiting for storage"
        self.total, self.answers = None, {}
        self.messages = [{"Message": f"<p>Dear user: Your order: TEST{n:04d}, box number: Z1234567 has arrived at Test Shop, please set the "
                          "pick-up method in time.</p>", "CreatedOn": f"2025-03-2{n}T14:26:04.7"} for n in (3, 2, 1)]
        self.__dict__.update(kw)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server_address[1]}"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json", status=200):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        s, url = self.server, urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        name = next((k for k in s.answers if url.path.endswith(k)), None)
        if "/api/" in url.path:
            time.sleep(s.delay)
        if url.path.endswith("auth/api/RefreshToken"):
            s.expired = False
        elif s.expired and url.path.endswith("orders/api/TransportPackage/"):
            return self.send({"ErrCode": "400.152.1", "IsError": True})
        if name:
            return self.send(s.answers[name])
        if url.path == "/pressed":
            s.pressed.append(unquote(url.query))
            return self.send({})
        if url.path.endswith("orders/api/TransportPackage/"):
            at = (int(q["page_index"]) - 1) * int(q["page_size"])
            total = len(s.packages) if s.total is None else s.total
            return self.send({"IsError": False, "TotalRecordsCount": total, "TransportPackageList": s.packages[at:at + int(q["page_size"])]})
        if url.path.endswith("orders/api/ExpressTraces"):
            return self.send({"IsError": False, "Trace": [] if q["ExpressNo"] == "TEST0004" else trace(q["ExpressNo"])})
        if url.path.endswith("user/api/CustomerNotification/"):
            return self.send({"IsError": False, "Notices": s.messages if q.get("typeId") == "3" else []})
        if "/api/" in url.path:
            return self.send({"IsError": False})
        if url.path == "/fake.js":
            head = b"window.FAKE=" + json.dumps(s.mode).encode() + b";\n"
            return self.send(head + (HERE / "fake_loda" / "fake.js").read_bytes(), "text/javascript")
        self.send((HERE / "fake_loda" / "index.html").read_bytes(), "text/html")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ok = body == {"user": USER, "password": PASSWORD}
        self.server.pressed.append("sent login")
        self.send({"AccessToken": SECRET} if ok else {"ErrCode": "Bad", "ErrMsg": "Wrong password", "IsError": True})


@unittest.skipUnless(WIN or os.environ.get("LODA_CHROME"), "needs LODA_CHROME")
class WebCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        paths = {"ORDERS": "orders.json", "LATEST": "latest.json", "HISTORY": "history.jsonl", "SETTINGS": "settings.json",
                 "RUNLOG": "runs.jsonl", "ERRSTATE": "errors.json", "TAGS": "tags.json"}
        for p in (patch.multiple(store, **{k: str(self.dir / v) for k, v in paths.items()}),
                  patch.object(engine, "RUNS_DIR", str(self.dir / "runs")), patch.object(lodaweb.android, "DATA", str(self.dir)),
                  patch.object(lodaweb, "PROFILE", str(self.dir / "browser")),
                  patch.object(lodaweb.credentials, "load", lambda: self.login)):
            p.start()
            self.addCleanup(p.stop)
        self.login, self.site, self.browsers = (USER, PASSWORD), None, []

    def browser(self):
        if WIN:
            import webview2 as module
        else:
            import chrome as module
        b = module.Browser(lodaweb.PROFILE, lodaweb.browser_flags(self.site.url))
        self.browsers.append(b)
        return b

    def check(self, **kw):
        if self.site is None:
            self.site = Site(**kw)
            self.addCleanup(self.site.server_close)
            self.addCleanup(self.site.shutdown)
        code = lodaweb.main(browser=self.browser, site=self.site.url)
        run = sorted((self.dir / "runs").iterdir())[-1]
        self.log = (run / "journal.log").read_text(encoding="utf-8")
        report = run / "report.txt"
        self.report = report.read_text(encoding="utf-8") if report.exists() else ""
        self.reason = (re.search(r"^reason:\s+(.*)$", self.report, re.M) or [None, ""])[1]
        self.run = run
        self.assertFalse((self.dir / "check.lock").exists())
        self.assertEqual([p for p in self.site.pressed if "DELETE" in p or "ALLOW" in p], [])
        everything = b"".join(f.read_bytes() for f in run.iterdir() if f.suffix != ".jpg")
        for secret in (SECRET, PASSWORD, USER):
            self.assertNotIn(secret.encode(), everything)
        if not WIN:
            self.assertIsNotNone(self.browsers[-1].p.poll(), "the browser is still running")
        return code

    def test_whole_check_from_logged_out(self):
        self.assertEqual(self.check(), 0, self.log_of())
        got = {p["no"]: p for p in json.loads((self.dir / "latest.json").read_text(encoding="utf-8"))["packages"]}
        self.assertEqual(sorted(got), [f"TEST{n:04d}" for n in range(1, 9)])
        one = got["TEST0001"]
        self.assertEqual((one["state"], one["record_time"]), ("Has been sent overseas", "2025-03-01 09:30"))
        self.assertEqual(one["timeline"], [
            {"time": "2025-03-10 08:00:00", "event": "Chinese warehouse receipt", "place": "Test City"},
            {"time": "2025-03-11 08:00:01", "event": "QC inspection and storage", "place": None},
            {"time": "2025-03-12 08:00:02", "event": "Sent to overseas warehouse", "place": "Test City", "shipment": "Z1234567",
             "transport": "Land Transportation"},
            {"time": "2025-03-13 08:00:03", "event": "Customs release", "place": "Test Shop"}])
        self.assertEqual((got["TEST0002"]["timeline"], got["TEST0004"]["timeline"]), ([], []))
        self.assertEqual(one["pickup_notice"], {"box": "Z1234567", "place": "Test Shop", "time": "2025-03-21 14:26:04"})
        self.assertNotIn("pickup_notice", got["TEST0002"])  # not received yet
        self.assertNotIn("track TEST0002", self.site.pressed)
        self.assertEqual([p for p in self.site.pressed if p.startswith("track")], [f"track TEST{n:04d}" for n in (1, 3, 4, 5, 6, 7, 8)])
        self.assertEqual(self.site.pressed.count("sent login"), 1)
        self.assertEqual([f.suffix for f in self.run.iterdir()], [".log"])
        # the second check is still signed in, and leaves a finished package alone
        latest = json.loads((self.dir / "latest.json").read_text(encoding="utf-8"))
        latest["packages"][0]["timeline"].append({"time": "2025-03-14 08:00:00", "event": "Self pickup", "place": None})
        (self.dir / "latest.json").write_text(json.dumps(latest), encoding="utf-8")
        self.site.pressed.clear()
        time.sleep(1)  # run folders are named by the second
        self.assertEqual(self.check(), 0, self.log_of())
        self.assertNotIn("sent login", self.site.pressed)
        self.assertNotIn("track TEST0001", self.site.pressed)
        again = json.loads((self.dir / "latest.json").read_text(encoding="utf-8"))["packages"][0]
        self.assertEqual(again["timeline"][-1]["event"], "Self pickup")

    def log_of(self):
        return getattr(self, "log", "") + getattr(self, "report", "")

    def test_wrong_password_is_tried_once_a_check_and_three_times_in_all(self):
        self.login = (USER, "wrong")
        self.assertEqual(self.check(), 1)
        self.assertIn("did not accept the saved login", self.reason)
        self.assertIn("Wrong password", self.reason)
        self.assertEqual((self.site.pressed.count("sent login"), store.settings()["web_login_failures"]), (1, 1))
        self.assertTrue(list(self.run.glob("*_before_press_login.jpg")) and (self.run / "page.html").exists())
        store.save_settings(web_login_failures=3)
        time.sleep(1)
        self.assertEqual(self.check(), 1)
        self.assertIn("no longer tried", self.reason)
        self.assertEqual(self.site.pressed.count("sent login"), 1)

    def test_no_saved_login(self):
        self.login = None
        self.assertEqual(self.check(), 1)
        self.assertIn("Save your Loda login", self.reason)
        self.assertEqual(self.site.pressed, [])

    def test_known_popup_is_cancelled_and_slow_answers_are_waited_for(self):
        self.assertEqual(self.check(mode={"popup": "known"}, delay=1.2, packages=[package(1), package(3)]), 0, self.log_of())
        self.assertGreaterEqual(self.site.pressed.count("cancel"), 1)  # it comes back on every page load

    def test_unknown_popup_stops(self):
        self.assertEqual(self.check(mode={"popup": "unknown"}), 1)
        self.assertIn("Big sale", self.reason)
        self.assertEqual(self.site.pressed, [])

    def test_unknown_page_stops(self):
        self.site = Site()
        self.assertEqual(lodaweb.main(test_unexpected=True, browser=self.browser, site=self.site.url), 1)
        self.assertEqual(self.site.pressed, [])
        self.assertFalse(store.runs()[-1]["ok"])

    def stops(self, words, **kw):
        self.assertEqual(self.check(**kw), 1, self.log_of())
        self.assertIn(words, self.reason)
        self.assertFalse((self.dir / "latest.json").exists())
        self.assertGreater(len(list(self.run.glob("*.jpg"))), 0)

    def test_filtered_list_is_never_saved(self):
        self.stops("filtered", mode={"filter": 1})

    def test_list_that_ends_early_is_never_saved(self):
        self.stops("ended after 8", total=9)

    def test_error_answer_for_the_list(self):
        self.stops("could not load the package list", answers={"orders/api/TransportPackage/": {"IsError": True, "ErrMsg": "busy"}})

    def test_error_answer_for_tracking(self):
        self.stops("could not load the tracking of TEST0001", answers={"orders/api/ExpressTraces": {"IsError": True}})

    def test_signed_out_in_the_middle_asks_the_login_only_once(self):
        self.stops("asked for the login again", mode={"loginLater": True})
        self.assertEqual(self.site.pressed.count("sent login"), 1)

    def test_messages_that_fail_do_not_spoil_the_check(self):
        self.assertEqual(self.check(packages=[package(1)], answers={"user/api/CustomerNotification/": {"IsError": True}}), 0, self.log_of())
        self.assertIn("Keeping previous confirmations", self.log)
        self.assertEqual(len(json.loads((self.dir / "latest.json").read_text(encoding="utf-8"))["packages"]), 1)

    def test_expired_session_is_renewed_by_the_page(self):
        self.assertEqual(self.check(packages=[package(1)], expired=True), 0, self.log_of())
        self.assertFalse(self.site.expired)

    def test_no_packages(self):
        self.assertEqual(self.check(packages=[]), 0, self.log_of())

    def test_time_limit_ends_the_check_and_the_browser(self):
        with patch.object(lodaweb, "LIMIT", 4):
            self.assertEqual(self.check(delay=2), 1)
        self.assertIn("took longer", self.reason)

    def test_browser_that_dies(self):
        browser = self.browser

        def dying():
            b = browser()
            real = b.cdp

            def cdp(method, *a, **kw):
                if method == "Page.captureScreenshot" and not WIN:
                    b.p.kill()
                return real(method, *a, **kw)
            if WIN:
                b._dead = "test"
            b.cdp = cdp if not WIN else real
            return b
        self.browser = dying
        self.assertEqual(self.check(), 1)


class RulesTests(unittest.TestCase):
    def test_the_only_things_it_can_press(self):
        js = lodaweb.script()
        block = js[js.index("const PRESS = {"):js.index("const numbers")]
        self.assertEqual(re.findall(r'^    "([a-z ]+)":', block, re.M),
                         ["open login", "login", "view tracking", "close tracking", "pickup messages", "cancel notifications"])
        self.assertEqual((js.count(".click()"), js.count(".dismiss()")), (1, 1))

    def test_no_secret_or_request_of_its_own(self):
        js = lodaweb.script()
        code = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
        for word in ("App_Key", "Sign\"", "AccessToken", "localStorage", "headers", "XMLHttpRequest", "sendBeacon"):
            self.assertNotIn(word, code)
        self.assertEqual(code.count("pageFetch.apply(this, arguments)"), 1)  # passes on the page's own request, unchanged

    def test_caches_are_cleared_only_over_the_limit_and_the_session_stays(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "EBWebView" / "Default"
            for name in ("Cache/a", "Service Worker/b", "Local Storage/leveldb/c", "Network/Cookies"):
                (base / name).parent.mkdir(parents=True, exist_ok=True)
                (base / name).write_bytes(b"x" * 600)
            lodaweb.tidy_profile(d, limit=2000)
            self.assertTrue((base / "Cache/a").exists())
            lodaweb.tidy_profile(d, limit=1000)
            self.assertEqual(sorted(p.name for p in base.rglob("*") if p.is_file()), ["Cookies", "c"])

    def test_only_loda_can_be_reached(self):
        self.assertIn("MAP * ~NOTFOUND , EXCLUDE wap.loda.com.kh , EXCLUDE *.loda.com.kh", lodaweb.browser_flags()[0])

    def test_which_way(self):
        s = dict(store.DEFAULT_SETTINGS)
        with patch.object(lodaweb.store, "settings", lambda: s), patch.object(lodaweb.credentials, "load", lambda: login):
            for win, way, done, login, want in ((False, None, False, None, "phone"), (True, None, False, None, "web"), (True, None, True, ("a", "b"), "try"),
                                                (True, None, True, None, "phone"), (True, "phone", True, ("a", "b"), "phone"), (True, "web", True, None, "web")):
                s.update(way=way, setup_done=done)
                with patch.object(lodaweb, "SUPPORTED", win):
                    self.assertEqual(lodaweb.way(), want)


if __name__ == "__main__":
    unittest.main()
