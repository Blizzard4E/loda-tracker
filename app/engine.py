"""Loda Tracker engine - one complete check.

Boots the phone, opens Loda, logs in if needed, reads every consolidation
package and its tracking timeline, saves the result, then shuts the phone down.
Anything unexpected stops the run with a report + screenshots in runs/<time>/.
"""
import json, os, re, subprocess, sys, time, warnings
from datetime import datetime
import xml.etree.ElementTree as ET

warnings.filterwarnings("ignore")
import android
import credentials
import loda
import store
import version

android.apply_env()
import uiautomator2 as u2

PKG = android.LODA_PKG
RUNS_DIR = os.path.join(android.DATA, "runs")
HERE = android.DATA
TS = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
T0 = time.time()
d = None


class Stop(Exception):
    """Something unexpected happened: end the run rather than guess."""


class Journal:
    """Step log + numbered screenshots for one run, kept in runs/<time>/.
    On failure everything is kept and report.txt says where and why it stopped.
    On success the screenshots are deleted and only the log stays."""

    def __init__(self):
        self.dir = os.path.join(RUNS_DIR, datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.makedirs(self.dir, exist_ok=True)
        self.lines, self.step_no, self.shot_no, self.step_name, self.expect = [], 0, 0, "-", "-"
        self.hide_login = False  # the login fields are filled: cover them in screenshots (reports get shared)

    def write(self, line):
        line = f"[{time.time() - T0:6.1f}s] {line}"
        print(line, flush=True)
        self.lines.append(line)
        with open(os.path.join(self.dir, "journal.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def step(self, name, expect):
        self.step_no += 1
        self.step_name, self.expect = name, expect
        self.write(f"STEP {self.step_no}: {name}  (expecting: {expect})")

    def shot(self, label):
        if d is None:
            return None
        self.shot_no += 1
        name = f"{self.shot_no:03d}_step{self.step_no}_{re.sub(r'[^A-Za-z0-9]+', '_', label)}.png"
        try:
            im = d.screenshot().convert("RGB")
            if self.hide_login:
                im.paste((90, 90, 90), LOGIN_FIELDS)
            im.save(os.path.join(self.dir, name))
            self.write(f"    screenshot {name}")
            return name
        except Exception:
            return None

    def fail(self, reason, tb=""):
        shot = self.shot("FAILED_unexpected_screen")
        report = [
            "LODA'S TRACKER - RUN FAILED",
            f"version:     {version.text()}",
            f"time:        {datetime.now():%Y-%m-%d %H:%M:%S}",
            f"stopped at:  STEP {self.step_no}: {self.step_name}",
            f"expected:    {self.expect}",
            f"reason:      {reason}",
            f"screenshot:  {shot or '(could not take one)'}",
            "",
            "Steps up to the failure (screenshots are taken before every tap):",
            *self.lines,
        ]
        if tb:
            report += ["", "Technical detail:", tb]
        with open(os.path.join(self.dir, "report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(report) + "\n")
        print(f"\nRUN FAILED at step {self.step_no} ({self.step_name}): {reason}")
        print(f"report and screenshots: {self.dir}")

    def success(self):
        for f in os.listdir(self.dir):
            if f.endswith(".png"):
                os.remove(os.path.join(self.dir, f))
        self.write("run OK - screenshots removed, journal.log kept")


J = None


def log(msg):
    if J:
        J.write(msg)
    else:
        print(f"[{time.time() - T0:6.1f}s] {msg}", flush=True)


# ---------- phone ----------
def connect(serial):
    if not serial:
        raise RuntimeError("Missing Loda emulator serial")
    last_error = None
    for attempt in range(5):
        try:
            if android.phone_serial() != serial:
                raise RuntimeError(f"{android.AVD} is no longer online at {serial}")
            dev = u2.connect(serial)
            dev.info
            return dev
        except Exception as e:
            last_error = e
            log(f"  connect attempt {attempt + 1} failed on {serial} ({type(e).__name__}: {e})")
            if attempt < 4:
                time.sleep(5)
    raise RuntimeError(f"could not connect to the {android.AVD} emulator at {serial}: {last_error}") from last_error


# ---------- screen helpers ----------
def nodes():
    return list(ET.fromstring(d.dump_hierarchy()).iter())


def bounds(n):
    l, t, r, b = map(int, re.findall(r"\d+", n.attrib["bounds"]))
    return l, t, r, b


def tap_node(n, label=None):
    l, t, r, b = bounds(n)
    label = label or (n.attrib.get("text") or n.attrib.get("content-desc") or "element")
    J.shot(f"before_tap_{label}")
    J.write(f"    tap '{label}' at ({(l + r) // 2},{(t + b) // 2})")
    d.click((l + r) // 2, (t + b) // 2)


def find(text=None, cls=None, starts=None):
    for n in nodes():
        a = n.attrib
        if a.get("package") != PKG:
            continue
        t = a.get("text") or ""
        if text is not None and t != text:
            continue
        if starts is not None and not t.startswith(starts):
            continue
        if cls and not a.get("class", "").endswith(cls):
            continue
        return n
    return None


def wait_for(timeout=20, **kw):
    end = time.time() + timeout
    while time.time() < end:
        n = find(**kw)
        if n is not None:
            return n
        time.sleep(1)
    return None


def wait_any(options, timeout=20):
    """options: {name: find-kwargs}. Returns (name, node) of the first that shows up."""
    end = time.time() + timeout
    while time.time() < end:
        for name, kw in options.items():
            n = find(**kw)
            if n is not None:
                return name, n
        time.sleep(1)
    return None, None


def tap(timeout=20, **kw):
    n = wait_for(timeout, **kw)
    if n is None:
        raise Stop(f"could not find {kw} on screen within {timeout}s")
    tap_node(n)
    return n


def permission_button():
    """The "Don't allow" button of an Android permission question, or None. Loda works without any."""
    for n in nodes():
        a = n.attrib
        if (a.get("package") or "").endswith(".permissioncontroller") and \
                re.search(r":id/permission_deny(_and_dont_ask_again)?_button$", a.get("resource-id") or ""):
            return n
    return None


def notice_cancel(ns):
    """The Cancel button of Loda's own "Enable Notifications" pop-up, or None. It comes after every start
    while notifications are off, with Chinese buttons whatever the language."""
    if not any(n.attrib.get("text") == "Enable Notifications" and n.attrib.get("package") == PKG for n in ns):
        return None
    found = [n for n in ns if n.attrib.get("package") == PKG and n.attrib.get("text") in ("取消", "Cancel")
             and n.attrib.get("class", "").endswith("Button")]
    return found[0] if len(found) == 1 else None


# ---------- app flow ----------
def tab_bar(im):
    """Looks at the actual pixels of the bottom strip (the page keeps closed pages
    hidden in its content, so the text tree alone can't say what's on screen).
    Returns None if no tab bar is showing, else which tab is selected (red):
    'home', 'me' or 'other'."""
    strip = [im.getpixel((x, y)) for x in range(0, 1080, 6) for y in range(2205, 2330, 6)]
    white = sum(1 for p in strip if min(p) > 248) / len(strip)
    grey = sum(1 for p in strip if max(p) < 160 and max(p) - min(p) < 30) / len(strip)
    if not (0.75 < white < 0.97 and grey > 0.008):
        return None

    def red(x0, x1):
        px = [im.getpixel((x, y)) for x in range(x0, x1, 4) for y in range(2205, 2330, 4)]
        return sum(1 for r, g, b in px if r > 200 and g < 120 and b < 150) / len(px)
    if red(863, 1080) > 0.04:
        return "me"
    if red(0, 217) > 0.04:
        return "home"
    return "other"


LOGIN_FIELDS = (100, 670, 985, 985)  # username and password boxes


def _login_button(im, green, blue):
    px = [im.getpixel((x, y)) for x in range(200, 880, 10) for y in range(1160, 1245, 10)]
    return sum(1 for r, g, b in px if r > 220 and green[0] < g < green[1] and blue[0] < b < blue[1]) / len(px) > 0.6


def login_button_showing(im):
    """True only if the big red Login button is really drawn on screen."""
    return _login_button(im, (40, 110), (70, 140))


def login_button_pale(im):
    """The same button greyed out to pink: the username or password is empty."""
    return _login_button(im, (140, 180), (155, 200))


POPUP_X = (1017, 386)  # the round close button of Loda's start-up warning (e.g. "Security Alert")


def popup_close_showing(im):
    """True only for Loda's start-up pop-up: a dark round button with a white X at the top right,
    over a dimmed page. Measured on the "Security Alert - Beware of fake accounts" warning."""
    import math
    cx, cy = POPUP_X
    ring = [(round(cx + r * math.cos(a)), round(cy + r * math.sin(a)))
            for r in (30, 38) for a in [i * math.pi / 8 + math.pi / 16 for i in range(16)]]
    strokes = [(cx + k, cy + k) for k in range(-14, 15, 2)] + [(cx + k, cy - k) for k in range(-14, 15, 2)]
    around = [(cx + 60, cy), (cx, cy - 60), (cx - 60, cy - 30)]
    dark = sum(1 for p in ring if im.getpixel(p)[0] < 130 and im.getpixel(p)[1] < 70)
    white = sum(1 for p in strokes if min(im.getpixel(p)) > 215)
    dimmed = all(100 < im.getpixel(p)[0] < 200 and max(im.getpixel(p)) < 215 for p in around)
    return dark >= 28 and white >= 26 and dimmed


def near(a, b, by):
    return all(abs(x - y) <= by for x, y in zip(a[:3], b))


def logo_showing(im):
    """Loda's start-up logo, an orange disc on white. On a new or busy phone it can stay for a minute."""
    orange = all(near(im.getpixel(p), (245, 121, 33), 25) for p in ((310, 1200), (770, 1200), (540, 975)))
    return orange and all(min(im.getpixel(p)[:3]) > 245 for p in ((100, 1200), (980, 1200), (540, 500), (540, 1900)))


def screen():
    """Which screen is really showing: pixels decide, text only fills in details
    (the page keeps closed pages hidden in its content)."""
    if permission_button() is not None:
        return "permission"
    texts = {n.attrib.get("text") or "" for n in nodes() if n.attrib.get("package") == PKG}
    im = d.screenshot().convert("RGB")
    tab = tab_bar(im)
    if tab == "me":
        if "Consolidation Packages" in texts:
            return "me_logged_in"
        if "User not logged in" in texts:
            return "me_logged_out"
        return "loading"
    if tab in ("home", "other"):
        return "home"
    if popup_close_showing(im):
        return "popup"
    if "Language" in texts and "Confirm" in texts:
        return "language"
    if "Select Your Country" in texts:
        return "country"
    if "Forgot Password" in texts:
        if login_button_showing(im):
            return "login"
        if login_button_pale(im):
            return "sign_in_required"
    if logo_showing(im):
        return "loading"
    if notice_cancel(nodes()) is not None:
        return "notice"
    return "unknown"


def tap_button(text, wide):
    """Tap a button by text, choosing by size: the page can hold a hidden copy of
    another page's button with the same text (e.g. two 'Login' buttons)."""
    for n in nodes():
        a = n.attrib
        if a.get("package") == PKG and a.get("text") == text and a.get("class", "").endswith("Button"):
            l, t, r, b = bounds(n)
            if (r - l > 600) == wide:
                tap_node(n)
                return
    raise Stop(f"button '{text}' not found on screen")


def login_form(ns):
    """(username, password, remember me) nodes of the login page, or None if it isn't exactly as known."""
    ns = [n for n in ns if n.attrib.get("package") == PKG]
    boxes = [n for n in ns if n.attrib.get("class", "").endswith("EditText")]
    remember = [n for n in ns if n.attrib.get("class", "").endswith("CheckBox")
                and n.attrib.get("text") == "Remember me"]
    if len(boxes) != 2 or len(remember) != 1 or [b.attrib.get("password") for b in boxes] != ["false", "true"]:
        return None
    l, t, r, b = LOGIN_FIELDS
    for box in boxes:
        x0, y0, x1, y1 = bounds(box)
        if x0 < l or y0 < t or x1 > r or y1 > b:
            return None
    return boxes[0], boxes[1], remember[0]


def remember_ticked(im):
    """Loda doesn't report the tick to Android, so look at it: the circle turns red."""
    r, g, b = im.getpixel((118, 1066))
    return r > 200 and g < 130


MAX_LOGIN_FAILURES = 3  # in a row, across checks: a wrong password must not get the account locked


def fill_login(user, password):
    """Type the saved login into the empty login page. Never logs what it types."""
    form = login_form(nodes())
    if form is None:
        raise Stop("the login page looks different than expected - not typing the saved login")
    J.hide_login = True
    log("  login page is empty - filling in the saved login")
    try:
        for i, value in enumerate((user, password)):
            box = d(packageName=PKG, className="android.widget.EditText", instance=i)
            b = box.info["bounds"]
            if (b["left"], b["top"], b["right"], b["bottom"]) != bounds(form[i]):
                raise RuntimeError
            box.set_text(value)
    except Exception:
        # the original error could contain the typed text
        raise Stop("could not type the saved login into the login page") from None
    if not remember_ticked(d.screenshot().convert("RGB")):
        tap_node(form[2])
    end = time.time() + 8
    while not login_button_showing(d.screenshot().convert("RGB")):
        if time.time() > end:
            raise Stop("typed the saved login but the Login button did not turn on")
        time.sleep(1)


def open_app_and_login():
    """Open Loda and get to the logged-in Me page. Only known screens get a tap;
    anything else is waited on briefly and then ends the run."""
    J.step("open Loda", "opening ad, then home / login page / country picker / start-up pop-up")
    d.app_stop(PKG)
    d.app_start(PKG)
    if "--test-unexpected" in sys.argv:
        # test only: leave Loda for the Android home screen to prove the failsafe stops
        time.sleep(12)
        log("  TEST: pressing the phone's Home button to show an unexpected screen")
        d.press("home")
    J.step("get to the logged-in Me page", "a known screen at every moment")
    end = time.time() + 240  # the first start on a new phone is slow
    last, unknown_since, logins, actions_here, popups = None, time.time(), 0, 0, 0
    failures, filled = store.settings()["login_failures"], False
    while time.time() < end:
        s = screen()
        if s != last:
            log(f"  screen: {s}")
            last, actions_here = s, 0
            time.sleep(1.5)  # act only on a screen seen twice in a row (pages flash during loading)
            continue
        if s != "unknown":
            unknown_since = time.time()
        if actions_here >= 3:
            raise Stop(f"tapped 3 times on the '{s}' screen and it did not change")

        if s == "me_logged_in":
            log("logged in, on Me tab")
            J.hide_login = False
            if failures:
                store.save_settings(login_failures=0)
            return
        elif s == "home":
            tap(text="Me", cls="View")
        elif s == "me_logged_out":
            tap_button("Login", wide=False)
        elif s == "popup":
            popups += 1
            if popups > 3:
                raise Stop("the start-up pop-up came back 3 times after closing it")
            J.shot("before_tap_close_popup")
            J.write(f"    tap 'close pop-up (X)' at {POPUP_X}")
            d.click(*POPUP_X)
            time.sleep(2)
        elif s == "permission":
            n = permission_button()
            if n is not None:
                tap_node(n, "Don't allow")
        elif s == "notice":
            n = notice_cancel(nodes())
            if n is not None:
                tap_node(n, "Cancel (notifications)")
        elif s == "country":
            tap(text="Cambodia")
        elif s == "language":
            tap(text="English")
            time.sleep(1)
            tap(text="Confirm", cls="Button")
        elif s == "sign_in_required":
            saved = credentials.load()
            if not saved:
                raise Stop("Loda is signed out. Save your Loda login in Settings, then check again.")
            if filled:
                raise Stop("Loda emptied the login page again after the saved login was filled in")
            if failures >= MAX_LOGIN_FAILURES:
                raise Stop(f"the saved login failed {failures} times in a row, so it's no longer tried. "
                           "Save your Loda login again in Settings.")
            fill_login(*saved)
            filled = True
        elif s == "login":
            logins += 1
            if logins > 3:
                raise Stop("login failed 3 times")
            time.sleep(2)  # page briefly draws doubled up
            if filled:
                failures += 1  # counted before trying; reset once logged in
                store.save_settings(login_failures=failures)
            tap_button("Login", wide=True)
            # wait until the login page is really gone before deciding anything else
            gone_by = time.time() + 20
            while login_button_showing(d.screenshot().convert("RGB")):
                if time.time() > gone_by:
                    raise Stop("tapped Login but the login page did not go away within 20s"
                               + (" - is the login saved in Settings right?" if filled else ""))
                time.sleep(1)
            time.sleep(3)
        elif s == "loading":
            pass
        elif time.time() - unknown_since > 30:
            # the opening ad lasts ~10s; anything unknown for 30s is unexpected (e.g. the pop-up ad)
            raise Stop("unrecognised screen for 30s (pop-up ad? new page?) - not tapping anything")
        if s not in ("unknown", "loading"):
            actions_here += 1
        time.sleep(2)
    raise Stop(f"could not reach the logged-in Me page within 4 minutes (last screen: {last})")


SHIPMENT = re.compile(r"(Z\d{6,})(Land Transportation|Sea [Tt]ransportation)?")


def clean_event(text, package_no):
    """'Sent to overseas warehouseZ26121709437Land Transportation'
       -> ('Sent to overseas warehouse', 'Z26121709437', 'Land Transportation')"""
    text = text.replace(package_no, "")
    shipment = mode = None
    m = SHIPMENT.search(text)
    if m:
        shipment, mode = m.group(1), m.group(2)
        text = text[:m.start()] + " " + text[m.end():]
    return " ".join(text.split()), shipment, mode


def read_tracking(package_no):
    """Reads the whole timeline in the tracking panel (already open)."""
    end, empty_since = time.time() + 15, None
    while not _timeline_visible():
        if _no_records_showing():
            empty_since = empty_since or time.time()
            if time.time() - empty_since >= 3:  # steady, not a page still loading
                log(f"  {package_no}: tracking says there are no records yet")
                return []
        else:
            empty_since = None
        if time.time() > end:
            raise Stop(f"tracking panel for {package_no} did not open within 15s")
        time.sleep(1)
    # the first step's text carries the package number - make sure it's THIS package's panel
    receipts = [n.attrib.get("text") for n in nodes()
                if (n.attrib.get("text") or "").startswith("Chinese warehouse receipt")]
    if len(receipts) > 1:
        raise Stop(f"more than one tracking panel in the page ({len(receipts)}) - can't tell which is {package_no}")
    if receipts and package_no not in receipts[0]:
        raise Stop(f"tracking panel shows a different package ({receipts[0]}) than the one tapped ({package_no})")
    entries = []
    for _ in range(10):
        before = len(entries)
        for e in _timeline_on_screen(package_no):
            if e not in entries:
                entries.append(e)
        if len(entries) == before and before:
            break
        d.swipe(540, 2000, 540, 900, 0.4)
        time.sleep(1.2)
    if not entries:
        raise Stop(f"tracking panel for {package_no} opened but had no steps")
    return entries


def _no_records_showing():
    """Loda's empty tracking screen ("There are no more records" under its logo)."""
    return any("no more records" in (n.attrib.get("text") or "").lower()
               for n in nodes() if n.attrib.get("package") == PKG)


def _timeline_visible():
    return any(TS.match(n.attrib.get("text") or "") for n in nodes())


def _timeline_on_screen(package_no):
    out, cur = [], None
    for n in nodes():
        if n.attrib.get("package") != PKG or not n.attrib.get("class", "").endswith("TextView"):
            continue
        t = n.attrib.get("text") or ""
        if not t:
            continue
        if TS.match(t):
            cur = {"time": t, "event": None, "place": None}
            out.append(cur)
        elif cur is not None:
            if t.startswith("【") and cur["place"] is None:
                cur["place"] = t.strip("【】: ").strip()
            elif cur["event"] is None:
                cur["event"], ship, mode = clean_event(t, package_no)
                if ship:
                    cur["shipment"], cur["transport"] = ship, mode
    # drop a half-visible entry at the screen edge
    return [e for e in out if e["event"]]


NOT_RECEIVED = {"Waiting for storage"}  # Loda hasn't received it from the seller yet: no tracking steps


def read_cards_on_screen():
    """Returns visible cards: {no, state, time, button_node} with the View tracking button."""
    ns = [n for n in nodes() if n.attrib.get("package") == PKG]
    buttons = [n for n in ns if n.attrib.get("text") == "View tracking"]
    texts = [n for n in ns if (n.attrib.get("text") or "") and n.attrib.get("class", "").endswith("TextView")]
    cards, cur, want = [], None, None
    labels = {"State": "state", "Record time": "time", "Receiver": "receiver"}
    for n in texts:
        t = n.attrib["text"]
        if t.startswith("NO:"):
            cur = {"no": t[3:], "_top": bounds(n)[1]}
            cards.append(cur)
            want = None
        elif cur is not None and t in labels:
            want = labels[t]
        elif cur is not None and want:
            cur[want] = t
            want = None
    for c in cards:
        above = [b for b in buttons if bounds(b)[1] < c["_top"]]
        c["button"] = max(above, key=lambda b: bounds(b)[1]) if above else None
    # usable only if fully read and its button is fully on screen; a package Loda hasn't
    # received yet has nothing to track, so it needs no button (it's never tapped)
    return [c for c in cards if "state" in c and "time" in c and (c["state"] in NOT_RECEIVED or (
            c["button"] is not None and bounds(c["button"])[1] > 250 and bounds(c["button"])[3] < 2150))]


def on_package_list():
    """Package list really showing: its tab bar, and a red 'View tracking' button
    actually drawn where the page says one is (the tracking panel has the same
    tab bar and leaves the card text hidden underneath)."""
    im = d.screenshot().convert("RGB")
    if tab_bar(im) != "other":
        return False
    if find(text="No data") is not None and find(starts="NO:") is None:
        return True
    for n in nodes():
        if n.attrib.get("package") == PKG and n.attrib.get("text") == "View tracking":
            l, t, r, b = bounds(n)
            if t < 250 or b > 2150:
                continue
            px = [im.getpixel((x, y)) for x in range(l + 10, r - 10, 8) for y in range(t + 5, b - 5, 6)]
            if px and sum(1 for R, G, B in px if R > 220 and G < 110 and B < 140) / len(px) > 0.4:
                return True
    return False


def wait_package_list(timeout, why):
    end = time.time() + timeout
    while not on_package_list():
        if time.time() > end:
            raise Stop(f"package list not showing {why}")
        time.sleep(1)


def read_all_packages():
    J.step("open Consolidation Packages", "the package list")
    tap(text="Consolidation Packages")
    wait_package_list(20, "after tapping Consolidation Packages")
    time.sleep(1.5)
    if find(text="No data") is not None and find(starts="NO:") is None:
        log("no packages")
        return []
    done = {}
    finished = store.finished_packages()
    for scroll in range(30):
        new = 0
        for c in read_cards_on_screen():
            if c["no"] in done:
                continue
            if c["state"] in NOT_RECEIVED:
                log(f"  {c['no']}: {c['state']} - not received by Loda yet, nothing to track")
                done[c["no"]] = {"no": c["no"], "state": c["state"], "record_time": c["time"], "timeline": []}
                new += 1
                continue
            if c["no"] in finished:
                # picked up already: its tracking can't change, keep what was stored
                log(f"  {c['no']} was already picked up - not opening its tracking again")
                done[c["no"]] = dict(finished[c["no"]], state=c["state"], record_time=c["time"])
                continue
            J.step(f"read tracking of {c['no']}", "tracking panel for this package")
            log(f"  state on card: {c['state']}")
            tap_node(c["button"], f"View tracking {c['no']}")
            time.sleep(2.5)
            timeline = read_tracking(c["no"])
            log(f"  {len(timeline)} tracking steps" + (f", last: {timeline[-1]['event']}" if timeline else ""))
            J.shot(f"tracking_{c['no']}")
            d.press("back")
            time.sleep(2)
            wait_package_list(10, f"after closing tracking of {c['no']}")
            done[c["no"]] = {"no": c["no"], "state": c["state"], "record_time": c["time"],
                             "timeline": timeline}
            new += 1
            break  # screen changed (panel opened/closed) - re-read before the next card
        if new:
            continue
        # nothing new on this screen - scroll down; stop when the screen doesn't change
        J.step("scroll the package list", "more cards, or the end of the list")
        before = [c["no"] for c in read_cards_on_screen()]
        J.shot("before_scroll")
        d.swipe(540, 1900, 540, 700, 0.4)
        time.sleep(1.5)
        wait_package_list(10, "after scrolling")
        after = [c["no"] for c in read_cards_on_screen()]
        if after == before:
            log("reached the end of the list")
            break
    else:
        raise Stop("still finding new packages after 30 scrolls")
    if not done:
        raise Stop("package list showed cards but none could be read")
    return list(done.values())


# ---------- pickup messages ----------
PICKUP = re.compile(
    r"\bYour order\s*:\s*(?P<no>[A-Z0-9-]+)\s*,\s*box number\s*:\s*(?P<box>Z\d+)"
    r"\s+has arrived at\s+(?P<place>[^,]+),\s*please set the pick[- ]?up method\b", re.I)


def parse_pickups(texts):
    """Loda puts the timestamp immediately below each message. Ignore clipped rows."""
    for body, stamp in zip(texts, texts[1:]):
        match = PICKUP.search(" ".join(body.split()))
        if match and TS.fullmatch(stamp):
            yield match["no"].upper(), {"box": match["box"].upper(), "place": match["place"].strip(),
                                        "time": stamp}


def pickup_page():
    texts = []
    for n in nodes():
        a = n.attrib
        if a.get("package") != PKG or not a.get("class", "").endswith("TextView"):
            continue
        if a.get("text") and 460 <= bounds(n)[1] < 2167:
            texts.append(a["text"].strip())
    return texts


def read_pickups():
    J.step("read pickup messages", "Message > Pick Up Message")
    nav = wait_for(timeout=5, text="Message", cls="View")
    if nav is None or bounds(nav)[1] < 2100 or not on_package_list():
        raise Stop("Message tab not found on the package list")
    tap_node(nav, "Message")
    tab = wait_for(timeout=12, text="Pick Up Message", cls="TextView")
    if tab is None or not 240 <= bounds(tab)[1] <= 460:
        raise Stop("Pick Up Message tab not found")
    tap_node(tab, "Pick Up Message")
    end = time.monotonic() + 12
    previous, found = None, {}
    for _ in range(30):
        time.sleep(1.5)
        texts = pickup_page()
        while previous is None and not any(TS.fullmatch(t) or t in ("~ No more ~", "No data") for t in texts):
            if time.monotonic() >= end:
                raise Stop("Pickup messages did not load")
            time.sleep(1)
            texts = pickup_page()
        for no, notice in parse_pickups(texts):
            key = (no, notice["box"])
            if key not in found or found[key]["time"] < notice["time"]:
                found[key] = notice
        if texts == previous or "~ No more ~" in texts or "No data" in texts:
            break
        previous = texts
        # Stay inside the message body, away from the delete buttons on the right.
        d.swipe(500, 1900, 500, 1000, 0.4)
    return found


def check_pickups(packages):
    if not packages:
        return
    try:
        notices = read_pickups()
    except Exception as exc:
        # A missing inbox must not discard the package tracking already read.
        log(f"  Pickup messages unavailable ({type(exc).__name__}: {exc}). Keeping previous confirmations.")
        return
    count = 0
    for p in packages:
        if p["state"] in NOT_RECEIVED or store.describe(p)["stage"] == "picked":
            continue
        boxes = {e["shipment"].upper() for e in p["timeline"] if e.get("shipment")}
        matches = [notice for (no, box), notice in notices.items()
                   if no == p["no"].upper() and (not boxes or box in boxes)
                   and notice["time"] >= (p.get("record_time") or "")]
        if len(matches) == 1:
            p["pickup_notice"] = matches[0]
            count += 1
    log(f"  Pickup messages confirmed {count} uncollected package(s)")


# ---------- summary ----------
def save(packages):
    changes = store.save_check(packages)
    print("\n===== RESULT =====")
    for p in packages:
        tag = "  [NEW]" if p["no"] in changes["new"] else "  [CHANGED]" if p["no"] in changes["changed"] else ""
        print(f"{p['no']}{tag}  {p['state']}  ({len(p['timeline'])} tracking steps)")
    print("==================")


def note_loda(serial):
    """Remember which version of Loda is on the phone. Not knowing it never stops a check."""
    try:
        now = loda.installed(serial)
        if now:
            log(f"  Loda {now['name']}")
            store.save_settings(loda_installed=now["name"])
            return
    except Exception as e:
        log(f"  Loda's version is unknown ({type(e).__name__})")
        return
    if not android.loda_installed() and android.phone_serial() == serial:
        raise Stop("Loda isn't installed on the phone. Install it in Settings > Setup, then check again.")


def outdated_note():
    s = store.settings()
    if not loda.is_newer(s["loda_newest"], s["loda_installed"]):
        return ""
    return (f" - Loda is out of date: the phone has {s['loda_installed']} and the newest is {s['loda_newest']}. "
            "Update Loda, then check again.")


def main(window=False, test_unexpected=False):
    global d, J
    import traceback
    if test_unexpected:
        sys.argv.append("--test-unexpected")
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
    d = None
    J = Journal()
    ok = False
    try:
        try:
            store.prepare()  # this process can be the first to run after an update
        except store.DataError as e:
            raise Stop(str(e))
        if android.phone_running():
            log("phone already running - stopping it first")
            android.stop_phone()
            time.sleep(3)
        J.step(f"boot phone ({'window' if window else 'headless'}, cold start)", "phone booted")
        serial = android.start_phone(window, os.path.join(J.dir, "emulator.log"))
        J.step(f"connect to {android.AVD} ({serial})", "automation connection")
        d = connect(serial)
        w, h = d.window_size()
        log(f"  {serial} screen: {w}x{h}")
        if (w, h) != (1080, 2400):
            raise Stop(f"phone screen is {w}x{h}, the tracker is built for 1080x2400")
        note_loda(serial)
        # allowed up front: otherwise Android asks once, and Loda asks again after every start
        android.adb("-s", serial, "shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS")
        open_app_and_login()
        packages = read_all_packages()
        check_pickups(packages)
        J.step("save results", "-")
        save(packages)
        ok = True
    except Stop as e:
        J.fail(str(e) + ("" if test_unexpected else outdated_note()))
    except Exception as e:
        J.fail(f"{type(e).__name__}: {e}" + ("" if test_unexpected else outdated_note()), traceback.format_exc())
    finally:
        log("shutting phone down")
        try:
            android.stop_phone()
        except Exception:
            pass
        if ok:
            J.success()
        log("done")
        store.record_run(os.path.basename(J.dir), ok)
        try:
            os.remove(lock)
        except OSError:
            pass
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main("--window" in sys.argv, "--test-unexpected" in sys.argv))
