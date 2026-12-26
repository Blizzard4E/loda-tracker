"""Loda Tracker data: your orders (names, tags), the latest check results,
settings and run history. Plain JSON files in the app's data folder."""
import json, os, threading
from datetime import datetime

import android

DIR = android.DATA
ORDERS = os.path.join(DIR, "orders.json")
LATEST = os.path.join(DIR, "latest.json")
HISTORY = os.path.join(DIR, "history.jsonl")
SETTINGS = os.path.join(DIR, "settings.json")
RUNLOG = os.path.join(DIR, "runs.jsonl")
ERRSTATE = os.path.join(DIR, "errors.json")  # which failed runs were removed, seen, or fixed by a retry
_lock = threading.Lock()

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


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ---------- settings ----------
DEFAULT_SETTINGS = {
    "setup_done": False,
    "filter": {"stage": "all", "tag": "", "search": "", "sort": "updated"},
    "check_times": [],        # "HH:MM" times of day for automatic checks
    "schedule_since": None,   # when the times were last changed
    "last_auto_attempt": None,
    "theme": "dark",
    "tag_colors": {},
    "tray_hint_shown": False,
    "login_failures": 0,  # saved login: tries in a row that did not get in
    "retries": 1,  # scheduled checks: tries again this many times before it counts as failed
}


def settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(_read(SETTINGS, {}))
    return s


def save_settings(**changes):
    with _lock:
        s = settings()
        s.update(changes)
        _write(SETTINGS, s)
        return s


# ---------- orders ----------
def orders():
    return _read(ORDERS, {})


def upsert_order(no, name=None, tags=None):
    no = no.strip().upper().replace("NO:", "").strip()
    if not no:
        raise ValueError("tracking number is empty")
    with _lock:
        o = orders()
        cur = o.get(no, {"name": "", "tags": [], "added": datetime.now().isoformat(timespec="seconds")})
        if name is not None:
            cur["name"] = name.strip()
        if tags is not None:
            cur["tags"] = sorted({t.strip() for t in tags if t.strip()}, key=str.lower)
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
            if p.get("pickup_notice") and describe(p)["stage"] == "picked":
                del p["pickup_notice"]
            if old is None:
                new.append(p["no"])
                p["changed_at"] = now
            elif (_real_steps(old) != _real_steps(p) or old.get("state") != p.get("state")
                  or old.get("pickup_notice") != p.get("pickup_notice")):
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
    elif notice:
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
        "eta": est["time"][:10] if est and est["time"] > now and stage in ("china", "transit") else None,
        "shipment": next((e.get("shipment") for e in tl if e.get("shipment")), None),
    }


def view():
    latest = _read(LATEST, {})
    found = {p["no"]: p for p in latest.get("packages", [])}
    items = []
    for no, o in orders().items():
        p = found.get(no)
        item = {"no": no, "name": o.get("name", ""), "tags": o.get("tags", []), "added": o.get("added")}
        if p:
            item.update(describe(p))
            item.update({"state": p.get("state"), "timeline": p.get("timeline", []),
                         "changed_at": p.get("changed_at"), "record_time": p.get("record_time")})
        else:
            item.update({"stage": "missing" if latest.get("checked_at") else "unchecked",
                         "step": 0, "steps_total": len(STEPS), "timeline": []})
        items.append(item)
    counts = {k: 0 for k in STAGES}
    for i in items:
        counts[i["stage"]] += 1
    r = runs()
    return {
        "items": items,
        "counts": counts,
        "stages": STAGES,
        "checked_at": latest.get("checked_at"),
        "last_run": r[-1] if r else None,
        "tags": sorted({t for i in items for t in i["tags"]}, key=str.lower),
    }
