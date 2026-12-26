"""Check times of day, and working out which check is due.

The user picks times like 07:00, 12:00 and 19:00. A time counts as missed when it
passed without a check starting after it (the computer was off, asleep, or the app
was closed). However many were missed, only one catch-up check runs: the newest
missed time is what matters, since one check brings everything up to date.
"""
from datetime import datetime, timedelta

LOOKBACK_DAYS = 8  # far enough back that a long weekend away still counts as missed


def clean_times(times):
    """Valid, sorted, unique "HH:MM" strings."""
    out = set()
    for t in times or []:
        try:
            h, m = str(t).strip().split(":")
            h, m = int(h), int(m)
        except ValueError:
            continue
        if 0 <= h <= 23 and 0 <= m <= 59:
            out.add(f"{h:02d}:{m:02d}")
    return sorted(out)


def _slot(day, t):
    h, m = map(int, t.split(":"))
    return datetime(day.year, day.month, day.day, h, m)


def next_slot(times, now):
    """The next scheduled time after now, or None when no times are set."""
    times = clean_times(times)
    for d in range(0, 2):
        day = now.date() + timedelta(days=d)
        for t in times:
            s = _slot(day, t)
            if s > now:
                return s
    return None


def last_slot(times, now):
    """The most recent scheduled time at or before now, or None."""
    times = clean_times(times)
    for d in range(0, LOOKBACK_DAYS + 1):
        day = now.date() - timedelta(days=d)
        for t in reversed(times):
            s = _slot(day, t)
            if s <= now:
                return s
    return None


def missed(times, now, last_start, since=None):
    """The scheduled time that was missed and still needs its check, or None.

    last_start: when the most recent check (or scheduled attempt) started.
    since: when the schedule was last changed; times before that never count,
    so adding 07:00 at 10:00 doesn't fire a check straight away.
    """
    s = last_slot(times, now)
    if s is None:
        return None
    if since and s < since:
        return None
    if last_start and last_start >= s:
        return None
    return s
