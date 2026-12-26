"""Keeps the data folder small: old runs with their screenshots, and logs that only grow.

Nothing here may ever fail a check: what can't be deleted now is tried again next time.
"""
import os, re, shutil

import android
import store

KEEP_OK = 5  # successful runs: only a short log each
LOG_LIMIT = 1024 * 1024
RUN_ID = re.compile(r"\d{8}-\d{6}")


def _runs_dir():
    return os.path.join(android.DATA, "runs")


def folders():
    """The run folders by ID. Anything with another name isn't ours to touch."""
    try:
        return sorted(e.name for e in os.scandir(_runs_dir()) if RUN_ID.fullmatch(e.name) and e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def errors():
    """The runs the Errors tab lists, oldest first."""
    removed = store.error_state()["removed"]
    return [r for r in store.runs() if not r["ok"] and r["id"] not in removed
            and os.path.exists(os.path.join(_runs_dir(), r["id"], "report.txt"))]


def remove_run(run_id):
    """Delete one run's folder. True if it is gone."""
    if not RUN_ID.fullmatch(run_id):
        return False
    path = os.path.join(_runs_dir(), run_id)
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.exists(path)


def over(keep):
    """The error runs beyond the newest `keep`. The newest failure always stays."""
    ids = [r["id"] for r in errors()]
    return ids[:-max(1, keep)]


def old_runs():
    """Delete what is over the limits. The run in progress has no line in runs.jsonl yet, so it is never here."""
    gone = [i for i in over(store.settings()["keep_errors"]) if remove_run(i)]
    if gone:
        store.update_error_state(removed=gone)
    there = set(folders())
    for i in [r["id"] for r in store.runs() if r["ok"] and r["id"] in there][:-KEEP_OK]:
        remove_run(i)


def trim(path, limit=LOG_LIMIT, keep=None):
    """Over the limit: keep the newest half of a log, from the start of a line, and any older line `keep` wants."""
    try:
        if os.path.getsize(path) <= limit:
            return
        with open(path, "rb") as f:
            raw = f.read()
        cut = raw.find(b"\n", len(raw) // 2) + 1
        old = b"".join(line for line in raw[:cut].splitlines(True) if keep and keep(line))
        store._write_bytes(path, old + raw[cut:])
    except OSError:  # open in another program
        try:
            os.remove(path + ".tmp")
        except OSError:
            pass


def logs():
    there = [i.encode() for i in folders()]
    with store._lock:  # a check could be adding a line
        trim(store.HISTORY)
        # the Errors tab and the clean-up above find a run through its line here
        trim(store.RUNLOG, keep=lambda line: any(i in line for i in there))
    trim(android.SETUP_LOG)


def after_check():
    for job in (old_runs, logs):
        try:
            job()
        except Exception as e:
            print("clean-up:", type(e).__name__, flush=True)
