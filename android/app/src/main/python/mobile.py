"""The PC app's own code, on a phone: what Windows does there, Android does here.

Kotlin starts this with start(), and calls it with call() for the screens, scheduled() for background work.
`native` is the Kotlin object Native."""
import base64, contextlib, io, json, os, sys, threading, time, traceback, zipfile
from datetime import datetime

native = app = None


def start(kotlin, shared):
    """shared: a folder with the files the PC app opens beside its code."""
    global native, app
    if app is not None:
        return
    native = kotlin
    sys._MEIPASS = shared  # where the PC app looks for them, too, once it is installed
    import credentials
    credentials.SUPPORTED = True
    credentials._dpapi = lambda name, raw: bytes(native.crypt(name == "CryptProtectData", raw))
    import lodaweb, store
    lodaweb.SUPPORTED = True
    lodaweb.forget_session = native.forgetSession
    lodaweb.open_browser = Browser
    lodaweb.end_process = lambda code: print("a check did not end by itself", flush=True)
    store.prepare()
    if store.settings()["way"] != "web":
        store.save_settings(way="web")
    app = _phone()
    upload = app._sync.upload

    def upload_and_draw():
        before = app._sync.taken
        upload()
        if app._sync.taken != before:
            app.draw()
    app._sync.upload = upload_and_draw
    app._sync.start()
    app.draw()


class Browser:
    """What lodaweb.Page asks of a browser, on top of Android's hidden WebView."""

    def __init__(self):
        self.web = native.browser()

    def cdp(self, method, params=None, timeout=10):
        p = params or {}
        if method == "Page.addScriptToEvaluateOnNewDocument":
            self.web.open(p["source"])
        elif method == "Page.navigate":
            self.web.load(p["url"])
        elif method == "Runtime.evaluate":
            return self._evaluate(p["expression"], timeout)
        elif method == "Page.captureScreenshot":
            return {"data": base64.b64encode(bytes(self.web.picture())).decode()}
        return {}

    def _evaluate(self, expression, timeout):
        """While one page makes way for the next, Android can drop a question without an answer. Asking again is
        only safe where it changes nothing: which page this is, and what the script wants next."""
        script = "(function(){try{return {v:(" + expression + ")}}catch(e){return {e:String(e)}}})()"
        safe = expression.startswith("window.__loda ?") or "__loda.next(" in expression
        end = time.time() + timeout
        while True:
            try:
                r = json.loads(self.web.eval(script, 2 if safe else int(timeout))) or {}
            except Exception as e:
                if "Timeout" not in type(e).__name__ + str(e):
                    raise
                if safe and time.time() < end:
                    continue
                raise RuntimeError("Loda's page did not answer") from None
            if "e" in r:
                return {"exceptionDetails": {"exception": {"description": r["e"]}}}
            return {"result": {"value": r.get("v")}}

    def close(self):
        self.web.close()
        return True

    def peak_mb(self):
        return "?"


class _Lines(io.TextIOBase):
    def __init__(self, out):
        self.out = out

    def write(self, text):
        self.out.extend(line for line in text.splitlines() if line.strip())
        return len(text)


def _phone():
    import android, autostart, lodaweb, main, schedule, store

    class Phone(main.Api):
        """main.Api with the parts that belong to Windows replaced."""

        def boot(self):
            return dict(super().boot(), platform="android")

        def setup_status(self):
            return {"way": "web", "web_supported": True}

        def phone_state(self):
            return {"open": False, "opening": False}

        def _attempt(self, way, test_unexpected):
            with contextlib.redirect_stdout(_Lines(self.check["lines"])):
                try:
                    return lodaweb.main(test_unexpected, browser=lodaweb.open_browser, site=lodaweb.SITE) == 0
                finally:
                    self.draw()

        def set_check_times(self, times):
            r = super().set_check_times(times)
            native.plan(self.next_at())
            return r

        def next_at(self):
            """The next check time, in milliseconds, or 0."""
            t = schedule.next_slot(store.settings().get("check_times"), datetime.now())
            return int(t.timestamp() * 1000) if t else 0

        def open_site(self, name):
            native.openLink({"neon": "https://console.neon.tech/", "vercel": "https://vercel.com/account/tokens"}[name])

        def share_text(self, text):
            native.share(str(text))

        def add_widget(self, n):
            return native.addWidget(int(n))

        def export_error(self, run_id):
            d = os.path.join(android.DATA, "runs", os.path.basename(run_id))
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(os.listdir(d)):
                    z.write(os.path.join(d, f), f)
                z.writestr("system-info.json", json.dumps({"exported_at": datetime.now().isoformat(timespec="seconds"),
                                                           "phone": native.about(), "recent_runs": store.runs()[-20:]}, indent=2))
            name = f"loda-tracker-error-{os.path.basename(run_id)}.zip"
            native.saveFile(name, out.getvalue())
            return {"ok": True, "path": f"Downloads/{name}"}

        def draw(self):
            """Give the widgets what they show."""
            native.drawWidgets(json.dumps(widgets(), ensure_ascii=False))

    return Phone()


def call(name, args):
    """A command from the screens: JSON in, JSON out."""
    if name.startswith("_") or not callable(getattr(type(app), name, None)):
        raise ValueError("unknown command")
    result = getattr(app, name)(*json.loads(args))
    if name in CHANGES:
        app.draw()
    return json.dumps(result, ensure_ascii=False)


CHANGES = {"save_order", "delete_order", "rename_tag", "set_tag_color", "neon_connect", "save_settings", "finish_setup"}


def use_database(host, port):
    """Test builds: a database on the PC in place of Neon."""
    import neon, urllib.parse
    neon._open = lambda dsn: neon.pg.Connection(urllib.parse.urlsplit(dsn).username, password=urllib.parse.urlsplit(dsn).password,
                                                host=host, port=int(port), database="postgres", timeout=10)


def use_site(url):
    """Test builds: a made-up Loda site on the PC."""
    import lodaweb
    lodaweb.SITE = url


def scheduled(asked=False):
    """Now and then, in the background: run a check that is due, or see what the other device did.
    asked: someone tapped the arrow on a widget, so check now."""
    import schedule, store
    s = store.settings()
    taken = app._sync.taken
    if s["setup_done"] and not app.check["running"]:
        due = None if asked else schedule.missed(s.get("check_times"), datetime.now(), app._last_start(), app._since(s))
        if asked:
            app.run_check()
        elif due:
            store.save_settings(last_auto_attempt=datetime.now().isoformat(timespec="seconds"))
            app.run_check(retries=s.get("retries", 1), done_since=due.isoformat(timespec="seconds"))
        elif s.get("neon"):
            app._sync.upload()
    end = time.time() + 540  # Android ends background work after ten minutes
    while app.check["running"] and time.time() < end:
        time.sleep(1)
    native.checkEnded()  # the widgets don't have to wait for what follows
    for _ in range(40):  # let the result reach the online copy
        if not (app._sync.busy or app._sync._wake.is_set()):
            break
        time.sleep(1)
    app.draw()
    return app.next_at()


# ---------- the widgets ----------
GROUPS = (("ready", "Ready", "#4fc489", "#18794e"), ("way", "Coming", "#5e9ff0", "#2563b8"), ("outside", "Waiting", "#a68bf0", "#6d4fc9"))


STAGES = {"china": (1, "#a68bf0", "#6d4fc9"), "transit": (2, "#5e9ff0", "#2563b8"), "arrived": (3, "#e3c14b", "#8a6d00"),
          "ready": (4, "#4fc489", "#18794e"), "picked": (5, "#8d8a84", "#79756d")}


def stages(i):
    """How far a package is, as stages() in ui/pickup.js. Kotlin adds the words for the day."""
    if i["stage"] not in STAGES:
        return {}
    at, dark, light = STAGES[i["stage"]]
    if i["stage"] == "china" and not i.get("latest"):
        at = 0
    left = {0: "Not in storage yet", 3: "1 stage to pickup", 4: "Pick it up now", 5: "Picked up"}.get(at, f"{4 - at} stages to pickup")
    return {"stage": i["stage"], "at": at, "left": left, "dark": dark, "light": light, "pickup": i.get("pickup")}


def next_up(items):
    """Closest to pickup first, as next() in ui/pickup.js; those already picked up last."""
    known = [i for i in items if i["stage"] in STAGES]
    return sorted(known, key=lambda i: (i["stage"] == "picked", i["stage"] != "ready", (i.get("pickup") or {}).get("from") or "9", -stages(i)["at"], i["no"]))


def group_of(i):
    if i["stage"] in ("ready", "picked"):
        return i["stage"]
    return "outside" if i["stage"] in ("missing", "unchecked") or i["stage"] == "china" and not i.get("latest") else "way"


def solid(color):
    """A tag's own colour behind white text, darkened as in ui/app.js."""
    rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    line = lambda x: x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4
    k = 100
    while 1.05 / (sum(line(v * k / 25500) * w for v, w in zip(rgb, (0.2126, 0.7152, 0.0722))) + 0.05) < 4.5:
        k -= 1
    return "#" + "".join(f"{round(v * k / 100):02x}" for v in rgb)


def _day(t):
    d = datetime.fromisoformat(t)
    return f"{d:%b} {d.day}"


def side(group, i):
    if group == "outside":
        return f"ends in {i['no'][-4:]}"
    if group == "way" and i.get("eta"):
        return f"Around {_day(i['eta'])}"
    if group == "way" and i["stage"] in ("arrived", "china"):
        return "In Cambodia" if i["stage"] == "arrived" else "In China"
    if i.get("ready_since"):
        return _day(i["ready_since"])
    return _day(i["latest"]["time"]) if i.get("latest") else ""


def widgets():
    import store
    v, s = store.view(), store.settings()
    tags = {t["id"]: t for t in v["tags"]}
    order = sorted(v["items"], key=lambda i: i.get("changed_at") or i.get("added") or "", reverse=True)
    row = lambda i: {"name": i["name"] or "Unnamed package", "side": side(group_of(i), i), **stages(i),
                     "tags": [{"name": tags[t]["name"], "color": solid(tags[t]["color"])} for t in i["tags"]]}
    groups = {}
    for key, title, dark, light in GROUPS:
        items = [row(i) for i in order if group_of(i) == key]
        groups[key] = {"title": title, "dark": dark, "light": light, "count": len(items), "items": items}
    failed = v["last_run"] and not v["last_run"]["ok"]
    return {"dark": s["theme"] != "light", "ready": bool(s["setup_done"]), "groups": groups,
            "orders": [dict(row(i), no=i["no"], label=v["stages"][i["stage"]]) for i in next_up(order)],
            "note": f"Last check failed. Checked {_day(v['checked_at'])}" if failed and v["checked_at"] else ""}
