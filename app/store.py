"""Loda Tracker data: your orders (names, tags), the latest check results,
settings and run history. Plain JSON files in the app's data folder."""
import json, os, re, sys, threading, time, uuid
from datetime import date, datetime, timedelta

import android

DIR = android.DATA
ORDERS = os.path.join(DIR, "orders.json")
LATEST = os.path.join(DIR, "latest.json")
HISTORY = os.path.join(DIR, "history.jsonl")
SETTINGS = os.path.join(DIR, "settings.json")
RUNLOG = os.path.join(DIR, "runs.jsonl")
ERRSTATE = os.path.join(DIR, "errors.json")  # which failed runs were removed, seen, or fixed by a retry
TAGS = os.path.join(DIR, "tags.json")
DATA_VERSION = 2  # 2: tags are records with an ID; orders and the filter hold tag IDs, not names


class DataError(RuntimeError):
    """The saved data can't be used safely. The message is shown to the user as it is."""


def try_lock(f):
    """Lock an open file for this process, without waiting. The system frees it if the process dies."""
    try:
        if sys.platform == "win32":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


class _DataLock:
    """One writer at a time, across threads and across the app and the --run-check process."""
    def __init__(self):
        self._thread = threading.Lock()
        self._file = None

    def __enter__(self):
        self._thread.acquire()
        try:
            try:
                f = open(os.path.join(os.path.dirname(ORDERS), "data.lock"), "a+b")
            except OSError as e:
                raise DataError(f"Loda Tracker can't write to its data folder ({e.strerror or 'disk error'}). "
                                "Nothing was changed.") from None
            end = time.time() + 30
            while not try_lock(f):
                if time.time() > end:
                    f.close()
                    raise DataError("Loda Tracker's data is in use by another program. Try again in a moment.")
                time.sleep(0.05)
            self._file = f
        except BaseException:
            self._thread.release()
            raise

    def __exit__(self, *exc):
        try:
            if sys.platform == "win32":
                import msvcrt
                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            self._file.close()  # also unlocks on the Mac
        finally:
            self._thread.release()


_lock = _DataLock()

# The 11 tracking steps, in order, and the stage each belongs to.
STEPS = [
    ("Chinese warehouse receipt", "china"),
    ("QC inspection and storage", "china"),
    ("Sent to overseas warehouse", "transit"),
    ("declare at customs", "transit"),
    ("Customs release", "transit"),
    ("Expected to arrive in Cambodia", "transit"),
    ("Arrived at the terminal, to be shipped", "arrived"),
    ("Load and send to", "arrived"),
    ("Overseas warehouse receipt", "arrived"),
    ("Self pickup", "picked"),
    ("Customer has receipt", "picked"),
]
STAGES = {
    "china": "At China warehouse",
    "transit": "On the way",
    "arrived": "Arrived in Cambodia",
    "ready": "Ready for pickup",
    "picked": "Picked up",
    "missing": "Not in Loda",
    "unchecked": "Not checked yet",
}
# fallback when the tracking text is unfamiliar: the card's main state
STATE_STAGE = {
    "Waiting for storage": "china",
    "Warehousing": "china",
    "Has been sent overseas": "transit",
    "Signed overseas": "arrived",
    "Overseas has been released": "picked",
}


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _load(path):
    """Like _read, for files that must never be mistaken for empty: a missing file is {},
    but one that is there and can't be read raises DataError."""
    for n in range(5):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError
            return data
        except FileNotFoundError:
            return {}
        except ValueError:
            raise DataError(f"{os.path.basename(path)} is damaged and can't be read. Nothing was changed.") from None
        except OSError:
            time.sleep(0.1)  # e.g. a virus scanner has it open for a moment
    raise DataError(f"{os.path.basename(path)} can't be opened. Nothing was changed.")


def _write_bytes(path, raw):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    for n in range(20):
        try:
            return os.replace(tmp, path)
        except PermissionError:  # Windows: another process is reading the old file right now
            if n == 19:
                raise
            time.sleep(0.05)


def _write(path, data):
    _write_bytes(path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))


# ---------- settings ----------
DEFAULT_SETTINGS = {
    "setup_done": False,
    "filter": {"stage": "all", "tag": "", "search": "", "sort": "updated"},
    "check_times": [],        # "HH:MM" times of day for automatic checks
    "schedule_since": None,   # when the times were last changed
    "last_auto_attempt": None,
    "theme": "dark",
    "tray_hint_shown": False,
    "neon": None,    # {"host", "backed_up_at", "pending"} when the online backup is connected; never the login
    "vercel": None,  # {"url", "project"} when the sharing page is connected; never the token
    "way": None,  # how checks read Loda: "web" or "phone"; None is not decided yet (see lodaweb.way)
    "login_failures": 0,  # saved login: tries in a row that did not get in, on the phone
    "web_login_failures": 0,  # the same, on Loda's web page
    "loda_installed": None,  # Loda's version on the phone, as last seen
    "loda_newest": None,     # newest version on Google's public page
    "loda_asked": 0,         # when that page was last asked (time.time())
    "loda_not_now": None,    # the version the user chose "Not now" for
    "loda_notified": None,   # the version a "must update" notification was shown for
    "loda_failed": False,    # the last check (with its retries) failed
    "keep_errors": 20,  # older failed checks are deleted with their screenshots
    "retries": 1,  # scheduled checks: tries again this many times before it counts as failed
}


def settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(_load(SETTINGS))
    return s


def save_settings(**changes):
    with _lock:
        s = settings()
        s.update(changes)
        _write(SETTINGS, s)
        return s


# ---------- tags ----------
TAG_PALETTE = [  # same list and order as in ui/app.js
    "#e5484d", "#f76b15", "#ffb224", "#e2c044", "#a3c94a", "#4cc38a", "#12a594", "#05a2c2",
    "#3e9ff0", "#3e63dd", "#6e56cf", "#8e4ec6", "#ab4aba", "#d6409f", "#e93d82", "#ff7f7f",
    "#c2864a", "#978365", "#6b8e23", "#d4a017", "#7fa7ff", "#8b8d98",
]


def auto_color(name):
    """The colour a tag gets by itself. 1.0.x worked it out in the page from the name; same sum here."""
    n = 0
    for ch in name.lower():
        n = (n * 31 + ord(ch)) % 2**32
    return TAG_PALETTE[n % len(TAG_PALETTE)]


def _good_color(c):
    return isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)


def tags():
    """{id: {"name", "color"}}"""
    return _load(TAGS).get("tags", {})


def _write_tags(t):
    _write(TAGS, {"version": DATA_VERSION, "tags": t})


def _tag_id(t, name):
    """The ID of the tag with exactly this name, adding it to `t` if there is none."""
    for i, tag in t.items():
        if tag["name"] == name:
            return i
    i = str(uuid.uuid4())
    t[i] = {"name": name, "color": auto_color(name)}
    return i


def rename_tag(tag_id, name):
    name = (name or "").strip()
    if not name:
        raise ValueError("Enter a name.")
    with _lock:
        t = tags()
        if tag_id not in t:
            raise ValueError("That tag no longer exists.")
        if any(i != tag_id and tag["name"] == name for i, tag in t.items()):
            raise ValueError(f"You already have a tag called {name}.")
        t[tag_id]["name"] = name
        _write_tags(t)


def set_tag_color(tag_id, color):
    """color None: back to the automatic one."""
    if color is not None and not _good_color(color):
        raise ValueError("That isn't a colour.")
    with _lock:
        t = tags()
        if tag_id not in t:
            raise ValueError("That tag no longer exists.")
        t[tag_id]["color"] = color or auto_color(t[tag_id]["name"])
        _write_tags(t)


# ---------- getting the data ready ----------
def prepare():
    """Call before anything reads orders. Moves 1.0.x data (tags as names) to tag IDs, or raises
    DataError and leaves the files alone. Safe to run twice, from two processes, and after a crash."""
    with _lock:
        s, o, tag_file = _load(SETTINGS), _load(ORDERS), _load(TAGS)
        version = s.get("data_version", 1)
        if max(version, tag_file.get("version", 1)) > DATA_VERSION:
            raise DataError("This data was saved by a newer Loda Tracker. Install the latest version to open it.")
        t = tag_file.get("tags", {})
        try:
            named = {x for order in o.values() for x in order.get("tags", [])}
            ok = all(isinstance(x, str) for x in named) and all(isinstance(x["name"], str) for x in t.values())
        except (AttributeError, KeyError, TypeError):
            ok = False
        if not ok:
            raise DataError("orders.json or tags.json has something unexpected in it. Nothing was changed.")
        if version == DATA_VERSION:
            if not named <= t.keys():
                raise DataError("tags.json is missing or incomplete, so your tags can't be shown. Nothing was changed.")
            return
        try:
            _migrate(s, o, t, resumed=bool(tag_file))
        except OSError as e:
            raise DataError(f"Your data could not be updated ({e.strerror or 'disk error'}). "
                            "Your original files were kept.") from e


def _migrate(s, o, t, resumed):
    # tags.json is written after the backup, so if it exists the backup is already complete
    if not resumed:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        for path in (ORDERS, SETTINGS):
            if os.path.exists(path):
                with open(path, "rb") as f:
                    raw = f.read()
                _write_bytes(f"{path[:-5]}.backup-{stamp}.json", raw)
    colors, flt = s.get("tag_colors") or {}, dict(s.get("filter") or {})
    # keep names that are only in the colours or the filter too, so nothing is lost
    names = [x for order in o.values() for x in order.get("tags", [])] + list(colors) + [flt.get("tag") or ""]
    for name in names:
        if name and name not in t:  # `in t`: already an ID, from a run that was cut short
            i = _tag_id(t, name)
            if _good_color(colors.get(name)):
                t[i]["color"] = colors[name]
    _write_tags(t)
    ident = lambda name: name if name in t else _tag_id(t, name)
    if o:
        for order in o.values():
            order["tags"] = [ident(x) for x in order.get("tags", [])]
        _write(ORDERS, o)
    if flt.get("tag"):
        flt["tag"] = ident(flt["tag"])
    if flt:
        s["filter"] = flt
    s.pop("tag_colors", None)
    s["data_version"] = DATA_VERSION
    _write(SETTINGS, s)


# ---------- orders ----------
def orders():
    return _load(ORDERS)


def upsert_order(no, name=None, tag_names=None):
    """tag_names: as typed. A known name reuses its tag, a new one makes a tag."""
    no = no.strip().upper().replace("NO:", "").strip()
    if not no:
        raise ValueError("tracking number is empty")
    with _lock:
        o = orders()
        cur = o.get(no, {"name": "", "tags": [], "added": datetime.now().isoformat(timespec="seconds")})
        if name is not None:
            cur["name"] = name.strip()
        if tag_names is not None:
            t = tags()
            known = len(t)
            cur["tags"] = [_tag_id(t, x) for x in sorted({x.strip() for x in tag_names if x.strip()}, key=str.lower)]
            if len(t) > known:
                _write_tags(t)  # before the order that uses it
        o[no] = cur
        _write(ORDERS, o)
        return no


def delete_order(no):
    with _lock:
        o = orders()
        o.pop(no, None)
        _write(ORDERS, o)


# ---------- check results ----------
def _real_steps(p):
    return [(e["time"], e["event"]) for e in p.get("timeline", []) if not e["event"].startswith("Expected")]


def collected(timeline):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return any(e["time"] <= now and e["event"].lower().startswith(("self pickup", "customer has receipt"))
               for e in timeline)


def _ready_since(p):
    return p["pickup_notice"]["time"] if p.get("pickup_notice") else p.get("ready_since")


def save_check(packages):
    """Store a finished check. Packages found in Loda but not in your list are
    added unnamed, so nothing is missed. Returns which ones are new / changed."""
    with _lock:
        prev = {p["no"]: p for p in _read(LATEST, {}).get("packages", [])}
        now = datetime.now().isoformat(timespec="seconds")
        new, changed = [], []
        for p in packages:
            old = prev.get(p["no"])
            # Keep a verified notice if the inbox was unavailable or it scrolled
            # out of history. Never reuse one for a new order or a different box.
            saved = old.get("pickup_notice") if old else None
            if (saved and not p.get("pickup_notice") and p.get("record_time") == old.get("record_time")
                    and p.get("state") != "Waiting for storage"
                    and all(not e.get("shipment") or e["shipment"].upper() == saved["box"]
                            for e in p.get("timeline", []))):
                p["pickup_notice"] = saved
            elif (old and old.get("ready_since") and not p.get("pickup_notice") and p.get("state") != "Waiting for storage"
                    and p.get("record_time") == old.get("record_time")):
                p["ready_since"] = old["ready_since"]  # the other device saw the message
            if _ready_since(p) and describe(p)["stage"] == "picked":
                p.pop("pickup_notice", None)
                p.pop("ready_since", None)
            if old is None:
                new.append(p["no"])
                p["changed_at"] = now
            elif (_real_steps(old) != _real_steps(p) or old.get("state") != p.get("state")
                  or _ready_since(old) != _ready_since(p)
                  or (old.get("pickup_notice") and old["pickup_notice"] != p.get("pickup_notice"))):
                changed.append(p["no"])
                p["changed_at"] = now
            else:
                p["changed_at"] = old.get("changed_at", now)
        _write(LATEST, {"checked_at": now, "packages": packages})
        with open(HISTORY, "a", encoding="utf-8") as f:
            f.write(json.dumps({"checked_at": now, "packages": packages}, ensure_ascii=False) + "\n")
        o = orders()
        for p in packages:
            if p["no"] not in o:
                o[p["no"]] = {"name": "", "tags": [], "added": now, "auto": True}
        _write(ORDERS, o)
    return {"new": new, "changed": changed}


def checked_at():
    return _read(LATEST, {}).get("checked_at")


def record_run(run_id, ok):
    with _lock, open(RUNLOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": run_id, "ok": ok, "at": datetime.now().isoformat(timespec="seconds")}) + "\n")


def error_state():
    e = _read(ERRSTATE, {})
    return {k: set(e.get(k, [])) for k in ("removed", "seen", "recovered")}


def update_error_state(**add):
    """add=dict of key -> ids to add to that set."""
    with _lock:
        e = error_state()
        for k, ids in add.items():
            e[k] |= set(ids)
        _write(ERRSTATE, {k: sorted(v) for k, v in e.items()})


def finished_packages():
    """Packages already picked up at the last check: their tracking can't change any more,
    so a check keeps their stored record instead of opening their tracking again."""
    out = {}
    for p in _read(LATEST, {}).get("packages", []):
        if collected(p.get("timeline", [])):
            out[p["no"]] = p
    return out


def runs():
    out = []
    try:
        with open(RUNLOG, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


# ---------- the view the app shows ----------
def describe(p):
    """Stage, current step, ETA etc. for one checked package."""
    tl = p.get("timeline", [])
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    real = [e for e in tl if not e["event"].startswith("Expected") and e["time"] <= now]
    est = next((e for e in tl if e["event"].startswith("Expected")), None)
    latest = real[-1] if real else None
    stage = None
    if latest:
        for i, (name, st) in enumerate(STEPS):
            if latest["event"].lower().startswith(name.lower()[:18]):
                stage = st
                break
    # The card can be ahead of tracking. Collection supersedes an old invitation.
    card_stage = STATE_STAGE.get(p.get("state", ""))
    notice = p.get("pickup_notice")
    if card_stage == "picked" or collected(real):
        stage = "picked"
    elif _ready_since(p):
        stage = "ready"
    elif card_stage == "arrived":
        stage = "arrived"
    else:
        stage = stage or card_stage or "transit"
    step_no = tl.index(latest) + 1 if latest else 0
    return {
        "stage": stage,
        "step": step_no,
        "steps_total": len(STEPS),
        "latest": latest,
        "pickup_notice": notice if stage == "ready" else None,
        "ready_since": _ready_since(p) if stage == "ready" else None,
        "eta": est["time"][:10] if est and est["time"] > now and stage in ("china", "transit") else None,
        "shipment": next((e.get("shipment") for e in tl if e.get("shipment")), None),
    }


# ---------- when it can be picked up ----------
MESSAGE_AFTER = 225  # minutes from the pickup warehouse's receipt to Loda's pickup message, as seen so far
TRIP_DAYS = {"Sent to overseas warehouse": (4, 6), "QC inspection and storage": (4, 7), "Chinese warehouse receipt": (4, 7)}
ARRIVAL = "Overseas warehouse receipt"


def _step_time(p, name):
    return next((e["time"] for e in p.get("timeline", []) if e["event"].lower().startswith(name.lower()[:18])), None)


def _minutes(t):
    return int(t[11:13]) * 60 + int(t[14:16])


def expected_pickups(packages):
    """{no: {from, to, time, sure}}: the days, and the time of day when that is known, on which Loda's pickup
    message can be expected. sure: Loda named the day. Learned from the packages that arrived before.
    ios/core.js does the same."""
    came = [(p, _step_time(p, ARRIVAL)) for p in packages]
    came = [(p, t) for p, t in came if t]
    usual = sorted(_minutes(t) for _, t in came)
    trips = {}
    for name in TRIP_DAYS:
        days = [(date.fromisoformat(t[:10]) - date.fromisoformat(s[:10])).days for p, t in came for s in [_step_time(p, name)] if s]
        trips[name] = (min(days), max(days)) if len(days) >= 3 else TRIP_DAYS[name]
    out = {}
    for p in packages:
        if describe(p)["stage"] not in ("china", "transit", "arrived"):
            continue
        arrived = _step_time(p, ARRIVAL)
        day = arrived or next((e["time"] for e in p.get("timeline", []) if e["event"].startswith("Expected")), None)
        if day:
            at = _minutes(arrived) if arrived else usual[(len(usual) - 1) // 2] if usual else None
            at = None if at is None else min((at + MESSAGE_AFTER) // 30 * 30, 1410)
            out[p["no"]] = {"from": day[:10], "to": day[:10], "time": None if at is None else f"{at // 60:02}:{at % 60:02}", "sure": True}
            continue
        for name, (least, most) in trips.items():
            start = _step_time(p, name)
            if start:
                first = date.fromisoformat(start[:10])
                out[p["no"]] = {"from": (first + timedelta(days=least)).isoformat(), "to": (first + timedelta(days=most)).isoformat(), "time": None, "sure": False}
                break
    return out


def view():
    latest = _read(LATEST, {})
    pickups = expected_pickups(latest.get("packages", []))
    found = {p["no"]: p for p in latest.get("packages", [])}
    all_tags = tags()
    by_name = lambda i: all_tags[i]["name"].lower()
    items = []
    for no, o in orders().items():
        p = found.get(no)
        item = {"no": no, "name": o.get("name", ""), "added": o.get("added"),
                "tags": sorted((t for t in o.get("tags", []) if t in all_tags), key=by_name)}
        if p:
            item.update(describe(p))
            item.update({"state": p.get("state"), "timeline": p.get("timeline", []),
                         "changed_at": p.get("changed_at"), "record_time": p.get("record_time"), "pickup": pickups.get(no)})
        else:
            item.update({"stage": "missing" if latest.get("checked_at") else "unchecked",
                         "step": 0, "steps_total": len(STEPS), "timeline": []})
        items.append(item)
    counts = {k: 0 for k in STAGES}
    for i in items:
        counts[i["stage"]] += 1
    r = runs()
    used = {t for i in items for t in i["tags"]}
    return {
        "items": items,
        "counts": counts,
        "stages": STAGES,
        "checked_at": latest.get("checked_at"),
        "last_run": r[-1] if r else None,
        "tags": [dict(all_tags[i], id=i, used=i in used) for i in sorted(all_tags, key=by_name)],
    }


# ---------- what may leave this PC (see neon.py) ----------
BACKUP_SETTINGS = ("theme", "filter", "check_times", "retries", "vercel")
BACKUP_PACKAGE = ("no", "state", "record_time", "changed_at", "timeline", "ready_since")  # so never pickup_notice
SHARED_ITEM = ("no", "name", "stage", "step", "steps_total", "eta", "changed_at", "pickup")


def _shared_event(e):
    """Only Loda's 11 known steps, in our words. Text from Loda never goes out as it is: it could
    hold a pickup place or code, today or after an update of Loda."""
    name = next((n for n, _ in STEPS if e["event"].lower().startswith(n.lower()[:18])), "Status update")
    return {"time": e["time"], "event": name}


def shared_items():
    """[(item, tag IDs)] for the sharing page: tagged orders only, and only the fields listed here."""
    out = []
    for i in view()["items"]:
        if i["tags"]:
            item = {k: i.get(k) for k in SHARED_ITEM}
            item["latest"] = _shared_event(i["latest"]) if i.get("latest") else None
            item["timeline"] = [_shared_event(e) for e in i["timeline"]]
            out.append((item, i["tags"]))
    return out


def export_data():
    """(backup, shared items) of the same moment."""
    with _lock:
        s, latest = settings(), _load(LATEST)
        packages = [{k: p[k] for k in BACKUP_PACKAGE if k in p} for p in latest.get("packages", [])]
        for p, mine in zip(packages, latest.get("packages", [])):
            if mine.get("pickup_notice"):
                p["ready_since"] = mine["pickup_notice"]["time"]  # that it is ready, not where or which box
        return {
            "version": DATA_VERSION,
            "checked_at": latest.get("checked_at"),
            "orders": orders(),
            "tags": tags(),
            "latest": dict(latest, packages=packages),
            "settings": {k: s.get(k) for k in BACKUP_SETTINGS},
        }, shared_items()


def _checked(data):
    """(orders, tags, latest, settings) of an online backup, or raises DataError."""
    try:
        version, o, t, latest, s = (data[k] for k in ("version", "orders", "tags", "latest", "settings"))
        if version > DATA_VERSION:
            raise DataError("That backup was saved by a newer Loda Tracker. Install the latest version on this device too.")
        ok = (version == DATA_VERSION and all(isinstance(x, dict) for x in (o, t, latest, s))
              and all(isinstance(x["name"], str) and _good_color(x["color"]) for x in t.values())
              and {i for order in o.values() for i in order["tags"]} <= t.keys()
              and all(isinstance(p["no"], str) and isinstance(p["timeline"], list) for p in latest.get("packages", [])))
    except (KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise DataError("The online backup is damaged, so it can't be used.")
    return o, t, latest, s


def import_data(data):
    """Replace the orders, tags and results here with a backup from export_data(). Copies of the
    current files are kept in a dated folder first."""
    o, t, latest, s = _checked(data)
    with _lock:
        folder = os.path.join(os.path.dirname(ORDERS), "before-restore-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        try:
            os.makedirs(folder, exist_ok=True)
            for path in (ORDERS, TAGS, LATEST, SETTINGS):
                if os.path.exists(path):
                    with open(path, "rb") as f:
                        raw = f.read()
                    _write_bytes(os.path.join(folder, os.path.basename(path)), raw)
            # both sets of tags first: a crash in between must not leave orders without their tags
            _write_tags({**tags(), **t})
            _write(ORDERS, o)
            _write(LATEST, latest)
            cur = settings()
            cur.update({k: s[k] for k in BACKUP_SETTINGS if k in s})
            cur["schedule_since"] = datetime.now().isoformat(timespec="seconds")  # no catch-up check for old times
            _write(SETTINGS, cur)
            _write_tags(t)
        except OSError as e:
            raise DataError(f"The backup could not be restored ({e.strerror or 'disk error'}). "
                            f"What was here before is in the data folder, in {os.path.basename(folder)}.") from None


# ---------- in step with another device (see neon.py) ----------
def _synced():
    """Orders and tags as they were after the last sync. Always beside the orders it belongs to."""
    return os.path.join(os.path.dirname(ORDERS), "synced.json")


def _merge(base, mine, theirs):
    """What both sides want, compared with what they last agreed on. A change on one side counts; if both
    changed the same thing, mine does, unless mine was never filled in. Something changed here and deleted
    there, or the reverse, stays."""
    out = {}
    for k in {**theirs, **mine}:
        b, m, t = base.get(k), mine.get(k), theirs.get(k)
        if m == t or t == b:
            v = m
        elif m == b:
            v = t
        elif isinstance(m, dict) and isinstance(t, dict):
            v = _merge(b if isinstance(b, dict) else {}, m, t)
        else:
            v = t if m is None or b is None and not m else m  # empty here from the start is not a change
        if v is not None:
            out[k] = v
    return out


def _one_tag_per_name(t, theirs):
    """Both devices can make a tag with the same name. Keep the one that is online already, as links use its
    ID. Returns {dropped ID: kept ID}."""
    moved, names = {}, {}
    for i in sorted(t, key=lambda i: (i not in theirs, i)):
        name = t[i]["name"]
        if name not in names:
            names[name] = i
        elif i not in theirs:
            moved[i] = names[name]
        else:  # both may be in links: tell them apart instead
            n = 2
            while f"{name} ({n})" in names or any(x["name"] == f"{name} ({n})" for x in t.values()):
                n += 1
            t[i]["name"] = f"{name} ({n})"
            names[t[i]["name"]] = i
    for i in moved:
        del t[i]
    return moved


def amount(o, t):
    """How much someone filled in, to compare two devices. Loda's own part doesn't count: a check brings it back."""
    return {"orders": len(o), "named": sum(bool(x.get("name")) for x in o.values()),
            "tagged": sum(bool(x.get("tags")) for x in o.values()), "tags": len(t)}


def fuller(a, b):
    """Whether amount a is more than amount b."""
    work = lambda x: (x["named"] + x["tagged"] + x["tags"], x["orders"])
    return work(a) > work(b)


def merge_online(data):
    """Bring what the other device saved into the data here. Returns whether anything here changed."""
    theirs_o, theirs_t, theirs_latest, theirs_s = _checked(data)
    with _lock:
        base = _load(_synced())
        if base.get("sync_id") != data.get("sync_id"):
            base = {}  # another or a replaced backup: nothing was agreed on yet, so nothing gets deleted
        mine_o, mine_t, latest, s = orders(), tags(), _load(LATEST), settings()
        if not base and fuller(amount(theirs_o, theirs_t), amount(mine_o, mine_t)):  # joining: the fuller side wins
            t, o = _merge({}, theirs_t, mine_t), _merge({}, theirs_o, mine_o)
        else:
            t, o = _merge(base.get("tags", {}), mine_t, theirs_t), _merge(base.get("orders", {}), mine_o, theirs_o)
        for no in mine_o.keys() & theirs_o.keys() - base.get("orders", {}).keys():  # new to each other: keep both's tags
            o[no] = dict(o[no], tags=list(dict.fromkeys(theirs_o[no]["tags"] + mine_o[no]["tags"])))
        t = {**{i: x for i, x in {**mine_t, **theirs_t}.items() if any(i in y["tags"] for y in o.values())}, **t}
        moved = _one_tag_per_name(t, theirs_t)
        for order in o.values():
            order["tags"] = list(dict.fromkeys(moved.get(i, i) for i in order["tags"]))
        changed = False
        if t != mine_t:
            _write_tags({**mine_t, **t})  # first both: a crash in between must not leave orders without their tags
            changed = True
        if o != mine_o:
            _write(ORDERS, o)
            changed = True
        if t != mine_t:
            _write_tags(t)
        if (theirs_latest.get("checked_at") or "") > (latest.get("checked_at") or ""):
            known = {p["no"]: p for p in latest.get("packages", [])}
            for p in theirs_latest["packages"]:
                notice = known.get(p["no"], {}).get("pickup_notice")
                if notice and notice["time"] == p.get("ready_since"):
                    p["pickup_notice"] = notice
            _write(LATEST, theirs_latest)
            changed = True
        page, other = s["vercel"], theirs_s.get("vercel")  # taken whole: never one's address with the other's project
        if page == base.get("vercel") or not page and not base:
            page = other
        flt = s["filter"]
        if page != s["vercel"] or flt.get("tag") in moved:
            _write(SETTINGS, dict(_load(SETTINGS), vercel=page, filter=dict(flt, tag=moved.get(flt.get("tag"), flt.get("tag")))))
            changed = True
    return changed


def save_synced(data):
    """Remember what both sides have now."""
    with _lock:
        _write(_synced(), {"sync_id": data.get("sync_id"), "orders": data["orders"], "tags": data["tags"],
                        "vercel": data["settings"].get("vercel")})


def forget_synced():
    try:
        os.remove(_synced())
    except FileNotFoundError:
        pass
