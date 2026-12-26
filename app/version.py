"""The app's version. app/version.txt is the only place it is written; the installer reads it too.

Run as a program (by build_windows.bat) it writes build/version.txt, which also says which code was built and when.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def info():
    """{"version", "build"}; build is "" when running from the source code."""
    with open(os.path.join(getattr(sys, "_MEIPASS", HERE), "version.txt"), encoding="utf-8") as f:
        lines = f.read().split("\n") + [""]
    return {"version": lines[0].strip(), "build": lines[1].strip()}


def text():
    v = info()
    return f"{v['version']} ({'build ' + v['build'] if v['build'] else 'source code'})"


if __name__ == "__main__":
    import subprocess
    from datetime import datetime
    git = lambda *a: subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()
    try:
        code = git("rev-parse", "--short=7", "HEAD") + ("+changes" if git("status", "--porcelain", "--untracked-files=no") else "")
    except (OSError, subprocess.CalledProcessError):
        code = "unknown"  # built from a copy without git
    with open(os.path.join(HERE, "..", "build", "version.txt"), "w", encoding="utf-8") as f:
        f.write(f"{info()['version']}\n{code}, {datetime.now():%Y-%m-%d %H:%M}\n")
