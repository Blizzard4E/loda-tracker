"""Open Loda Tracker when the user logs in, so scheduled checks happen without opening it by hand.

Mac: a LaunchAgent file in ~/Library/LaunchAgents (per user, no admin rights).
Windows: a value under HKCU\\...\\CurrentVersion\\Run (per user, no admin rights).
The app is started with --at-login, which opens its window minimised.
"""
import os, plistlib, sys

LABEL = "app.lodatracker"
IS_MAC = sys.platform == "darwin"
IS_WIN = os.name == "nt"
MAC_PLIST = os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")
WIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_NAME = "LodaTracker"


def command():
    """How to start this copy of the app."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--at-login"]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py"), "--at-login"]


def enabled():
    if IS_MAC:
        return os.path.exists(MAC_PLIST)
    if IS_WIN:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_KEY) as k:
                winreg.QueryValueEx(k, WIN_NAME)
                return True
        except OSError:
            return False
    return False


def set_enabled(on):
    if IS_MAC:
        if on:
            os.makedirs(os.path.dirname(MAC_PLIST), exist_ok=True)
            with open(MAC_PLIST, "wb") as f:
                plistlib.dump({"Label": LABEL, "ProgramArguments": command(), "RunAtLoad": True,
                               "ProcessType": "Interactive"}, f)
        elif os.path.exists(MAC_PLIST):
            os.remove(MAC_PLIST)
    elif IS_WIN:
        import subprocess, winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, WIN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command()))
            else:
                try:
                    winreg.DeleteValue(k, WIN_NAME)
                except OSError:
                    pass
    else:
        raise RuntimeError("Open at login isn't supported on this system.")


def refresh():
    """If it's on, point it at this copy of the app (e.g. after moving it to Applications)."""
    if enabled():
        set_enabled(True)
