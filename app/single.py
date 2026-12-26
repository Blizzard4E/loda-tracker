"""Only one copy of the app at a time. A second launch asks the first to show its window, then exits.

The first copy holds a lock on app.lock; the system lets go of it however the app ends, crashes included.
--run-check is not a copy of the app and never comes here.
"""
import os, sys, threading, time

import store

LOCK = os.path.join(store.DIR, "app.lock")
SHOW = os.path.join(store.DIR, "show.request")
_held = []  # kept open for as long as the app runs


def claim(at_login=False):
    """True if this is the only copy. Otherwise asks the running one to show itself (not at login)."""
    f = open(LOCK, "a+b")
    if store.try_lock(f):
        _held.append(f)
        try:
            os.remove(SHOW)
        except OSError:
            pass
        return True
    f.close()
    if not at_login:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let the running copy come to the front
        open(SHOW, "wb").close()
    return False


def watch(show):
    """Call show() whenever another launch asks for the window."""
    def loop():
        while True:
            time.sleep(0.4)
            try:
                os.remove(SHOW)
            except OSError:
                continue
            try:
                show()
            except Exception as e:
                print("show window:", e, flush=True)
    threading.Thread(target=loop, daemon=True).start()


def installer_mutex():
    """Windows: lets the installer see that the app, or a check, is running (AppMutex in LodaTracker.iss)."""
    if sys.platform == "win32":
        import ctypes
        create = ctypes.WinDLL("kernel32").CreateMutexW
        create.restype = ctypes.c_void_p
        _held.append(create(None, False, "LodaTracker"))
