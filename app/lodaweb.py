"""One check through Loda's own web page, in a hidden browser.

The Loda script (loda_page.js) runs in the page and decides every step; this module does what it says:
load a page, take a screenshot, press, fill in the saved login, save the result. The browser itself is
in webview2.py. engine.py does the same job with the Android phone.
"""
import base64, json, os, re, shutil, sys, threading, time, traceback
from datetime import datetime
from urllib.parse import urlsplit

import android
import credentials
import store

SITE = "https://wap.loda.com.kh"
PROFILE = os.path.join(android.DATA, "loda-browser")  # holds Loda's session: never copy, log or export it
SUPPORTED = sys.platform == "win32"
WIDTH, HEIGHT, SCALE = 412, 915, 2.625  # a 1080x2400 phone
LIMIT = 180  # seconds for a whole check
MAX_LOGIN_FAILURES = 3
end_process = os._exit  # a check has its own process here; in the Android app it doesn't
CACHE_LIMIT = 50 * 1024 * 1024
CACHES = ("Cache", "Code Cache", "GPUCache", "Service Worker", "DawnGraphiteCache", "DawnWebGPUCache",
          "GrShaderCache", "ShaderCache", "GraphiteDawnCache")


def way():
    """How checks read Loda: 'web', 'phone' (the Android emulator), or 'try': the web first, and the phone
    if that fails. Someone who already used the phone is on 'try' until the web has worked once."""
    s = store.settings()
    if not SUPPORTED:
        return "phone"
    if s["way"] or not s["setup_done"]:
        return s["way"] or "web"
    return "try" if credentials.load() else "phone"  # without a saved login the web can't sign in


def script():
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "loda_page.js"), encoding="utf-8") as f:
        return f.read()


def browser_flags(site=SITE):
    """Only Loda's own servers can be reached: no ads, maps, chat or tracking of others."""
    host = urlsplit(site).hostname
    allowed = [host] if re.fullmatch(r"[\d.]+|localhost", host) else [host, "*." + host.split(".", 1)[1]]
    return ["--host-resolver-rules=MAP * ~NOTFOUND , " + " , ".join("EXCLUDE " + h for h in allowed),
            "--autoplay-policy=user-gesture-required", "--mute-audio"]


class Page:
    """Loda's page in a browser that offers cdp(method, params, timeout) -> dict."""

    def __init__(self, browser, site):
        self.browser, self.site = browser, site
        browser.cdp("Page.enable")
        browser.cdp("Emulation.setDeviceMetricsOverride",
                    {"width": WIDTH, "height": HEIGHT, "deviceScaleFactor": SCALE, "mobile": True})
        browser.cdp("Page.addScriptToEvaluateOnNewDocument", {"source": script()})

    def _eval(self, expression, timeout=10):
        r = self.browser.cdp("Runtime.evaluate", {"expression": expression, "returnByValue": True}, timeout)
        if r.get("exceptionDetails"):  # never the expression: it can hold the login
            what = (r["exceptionDetails"].get("exception") or {}).get("description") or "error"
            raise RuntimeError("the Loda script failed: " + what.splitlines()[0][:200])
        return r.get("result", {}).get("value")

    def call(self, name, *args):
        return json.loads(self._eval(f"JSON.stringify(__loda.{name}({', '.join(json.dumps(a) for a in args)}))"))

    def _id(self):
        return self._eval("window.__loda ? __loda.id : ''")

    def goto(self, path):
        before = self._id()
        r = self.browser.cdp("Page.navigate", {"url": self.site + path}, 30)
        if r.get("errorText"):
            return r["errorText"]
        end = time.time() + 20
        while self._id() in ("", before):
            if time.time() > end:
                return "the page did not start"
            time.sleep(0.1)
        return None

    def shot(self):
        """A small JPEG, with the login fields covered."""
        self.call("cover", True)
        try:
            r = self.browser.cdp("Page.captureScreenshot", {
                "format": "jpeg", "quality": 60,
                "clip": {"x": 0, "y": 0, "width": WIDTH, "height": HEIGHT, "scale": 0.5}}, 5)
        finally:
            self.call("cover", False)
        return base64.b64decode(r["data"])


def _journal():
    import engine

    class Journal(engine.Journal):
        page, slow = None, 0

        def shot(self, label):
            if self.page is None or self.slow >= 3:  # pictures are a record: they never hold up a check
                return None
            self.shot_no += 1
            name = f"{self.shot_no:03d}_step{self.step_no}_{re.sub(r'[^A-Za-z0-9]+', '_', label)}.jpg"
            try:
                data = self.page.shot()
                with open(os.path.join(self.dir, name), "wb") as f:
                    f.write(data)
                self.write(f"    screenshot {name}")
                return name
            except Exception as e:
                self.slow += 1
                self.write(f"    no screenshot ({type(e).__name__})")
                return None

        def fail(self, reason, tb=""):
            self.slow = min(self.slow, 2)  # one more try for the most useful picture
            if self.page is not None:
                try:
                    text = self.page.call("page")
                    with open(os.path.join(self.dir, "page.html"), "w", encoding="utf-8") as f:
                        f.write(text)
                except Exception as e:
                    self.write(f"    page not saved ({type(e).__name__})")
            super().fail(reason, tb)

        def success(self):
            for f in os.listdir(self.dir):
                if f.endswith(".jpg"):
                    os.remove(os.path.join(self.dir, f))
            self.write("run OK - screenshots removed, journal.log kept")

    return Journal()


def read_loda(page, J, deadline, first=None):
    """Follow the Loda script until it is done: (packages, messages). Raises engine.Stop."""
    from engine import Stop
    saved, finished = credentials.load(), store.finished_packages()
    given = {"haveLogin": bool(saved), "finished": sorted(finished)}
    failures, state = store.settings()["web_login_failures"], None

    def goto(path):
        J.write(f"  open {path}")
        problem = page.goto(path)
        if problem:
            raise Stop(f"Loda's site did not open ({problem}). Is the internet working?")

    J.step("open Loda's page", "the Me page")
    goto(first or "/tabs/me")
    while True:
        if time.time() > deadline:
            raise Stop(f"the check took longer than {LIMIT // 60} minutes")
        r = page.call("next", state, given)
        state, act = r["state"], r["act"]
        for line in r["log"]:
            J.write(line)
        if r["step"]:
            J.step(*r["step"])
        if state.get("loggedIn") and failures:
            failures = 0
            store.save_settings(web_login_failures=0)
        kind = act["kind"]
        if kind == "wait":
            time.sleep(act["ms"] / 1000)
        elif kind == "goto":
            goto(act["path"])
        elif kind == "press":
            J.shot("before_press_" + act["label"])
            if act["name"] == "login":  # counted before trying; reset once logged in
                failures += 1
                store.save_settings(web_login_failures=failures)
            J.write(f"    press '{act['label']}'")
            problem = page.call("press", act["name"], act["arg"]).get("error")
            if problem:
                raise Stop(problem)
        elif kind == "login":
            if failures >= MAX_LOGIN_FAILURES:
                raise Stop(f"the saved login failed {failures} times in a row, so it's no longer tried. "
                           "Save your Loda login again in Settings.")
            J.write("    fill in the saved login")
            if not page.call("fill", *saved)["ok"]:
                raise Stop("Loda's login page is not one this app knows")
        elif kind == "done":
            packages = [dict(finished[p["no"]], state=p["state"], record_time=p["record_time"])
                        if p["timeline"] is None else p for p in act["packages"]]
            return packages, act["messages"]
        elif kind == "stop":
            raise Stop(act["reason"])
        else:
            raise Stop(f"the Loda script asked for something unknown ({kind})")


def add_pickups(packages, messages, J):
    """The same matching rules as for the phone (engine.check_pickups), with messages read from the page."""
    import engine
    if messages is None:
        return
    found = {}
    for body, stamp in messages:
        for no, notice in engine.parse_pickups([body, stamp]):
            key = (no, notice["box"])
            if key not in found or found[key]["time"] < notice["time"]:
                found[key] = notice
    engine.J, engine.read_pickups = J, lambda: found
    engine.check_pickups(packages)


# ---------- the browser's own folder ----------
def _size(path):
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, files in os.walk(path) for f in files
               if os.path.exists(os.path.join(d, f)))


def tidy_profile(profile=PROFILE, limit=CACHE_LIMIT):
    """After the browser has ended: drop its caches when they are over the limit. The session stays."""
    roots = [os.path.join(profile, "EBWebView"), os.path.join(profile, "EBWebView", "Default")]
    caches = [p for p in (os.path.join(r, c) for r in roots for c in CACHES) if os.path.isdir(p)]
    size = sum(map(_size, caches))
    if size > limit:
        for p in caches:
            shutil.rmtree(p, ignore_errors=True)
    return size


def forget_session():
    """Another login, or none: Loda must not stay signed in as before."""
    shutil.rmtree(PROFILE, ignore_errors=True)


def open_browser():
    import webview2
    webview2.end_together()  # whatever happens to this process, its browser ends with it
    return webview2.Browser(PROFILE, browser_flags())


# ---------- one check ----------
def main(test_unexpected=False, browser=open_browser, site=SITE):
    from engine import Stop, save
    began = time.time()
    lock = os.path.join(android.DATA, "check.lock")
    try:
        if time.time() - os.path.getmtime(lock) >= 900:
            os.remove(lock)
    except FileNotFoundError:
        pass
    try:
        with open(lock, "x", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except FileExistsError:
        print("another check is already running")
        return 2

    J, b, ok = _journal(), None, False
    run_id = os.path.basename(J.dir)

    def finish():
        store.record_run(run_id, ok)
        try:
            os.remove(lock)
        except OSError:
            pass

    def too_long():  # the browser or this process hangs: end both, with a report
        J.page = None
        J.fail(f"the check took longer than {LIMIT // 60} minutes and was ended")
        finish()
        sys.stdout.flush()
        end_process(1)

    guard = threading.Timer(LIMIT + 15, too_long)
    guard.daemon = True
    guard.start()
    try:
        try:
            store.prepare()  # this process can be the first to run after an update
        except store.DataError as e:
            raise Stop(str(e))
        J.step("start the hidden browser", "a browser that answers")
        b = browser()
        J.page = Page(b, site)
        packages, messages = read_loda(J.page, J, began + LIMIT, "/tabs/unexpected" if test_unexpected else None)
        add_pickups(packages, messages, J)
        J.step("save results", "-")
        save(packages)
        ok = True
    except Stop as e:
        J.fail(str(e))
    except Exception as e:
        J.fail(f"{type(e).__name__}: {e}", traceback.format_exc())
    finally:
        J.page = None
        if b is not None:
            try:
                gone = b.close()
                J.write("browser ended" if gone else "the browser did not end by itself")
                cache = tidy_profile()
                J.write(f"{time.time() - began:.0f} s, at most {b.peak_mb()} MB of memory, "
                        f"browser folder {_size(PROFILE) // 2**20} MB (cache {cache // 2**20} MB)")
            except Exception as e:
                J.write(f"ending the browser: {type(e).__name__}: {e}")
        guard.cancel()
        if ok:
            J.success()
        J.write("done")
        finish()
    return 0 if ok else 1
