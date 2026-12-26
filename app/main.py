"""Loda Tracker - the app window.

    main.py               open the app
    main.py --run-check   run one check (the app starts this as a separate process)
"""
import base64, functools, html, http.server, json, os, socket, socketserver, subprocess, sys, threading, time, zipfile
from datetime import datetime

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import android  # noqa: E402
import autostart  # noqa: E402
import credentials  # noqa: E402
import loda  # noqa: E402
import lodaweb  # noqa: E402
import neon  # noqa: E402
import schedule  # noqa: E402
import single  # noqa: E402
import store  # noqa: E402
import tidy  # noqa: E402
import vercel  # noqa: E402
import version  # noqa: E402

UI_DIR = os.path.join(HERE, "ui")
PREFERRED_PORT = 47813
BACKUP_PORTS = list(range(47814, 47824))  # 10 backups


# ---------- local page server (127.0.0.1 only) ----------
def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port():
    saved = store.settings().get("port")
    for p in ([saved] if saved else []) + [PREFERRED_PORT] + BACKUP_PORTS:
        if p and port_free(p):
            return p
    return None


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def serve(port):
    handler = functools.partial(_Quiet, directory=UI_DIR)
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", port), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


PORT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{font:14px -apple-system,'Segoe UI',sans-serif;background:#151514;color:#ecebe7;display:grid;place-items:center;height:100vh;margin:0}
.box{background:#1d1d1b;border:1px solid #31302d;border-radius:10px;padding:28px 30px;width:360px}
h1{font-size:16px;margin:0 0 8px}p{color:#a19d95;margin:0 0 16px;line-height:1.45}
input{font:inherit;width:100%;box-sizing:border-box;padding:8px 10px;border:1px solid #31302d;border-radius:6px;background:#151514;color:#ecebe7}
button{margin-top:12px;font:inherit;padding:8px 14px;border:0;border-radius:6px;background:#f0883e;color:#1d1209;font-weight:500;cursor:pointer}
.err{color:#e0786b;margin-top:10px;min-height:1em}</style></head><body><div class="box">
<h1>Choose a port</h1><p>Loda Tracker shows its window through a private port on this computer.
Ports 47813&ndash;47823 are all in use by other programs. Enter another free port (1024&ndash;65535).</p>
<input id="p" placeholder="e.g. 52100" inputmode="numeric"><button onclick="go()">Use this port</button><div class="err" id="e"></div>
<script>async function go(){const v=parseInt(document.getElementById('p').value,10);
const r=await pywebview.api.use_port(v);if(r!==true)document.getElementById('e').textContent=r;}</script>
</div></body></html>"""


DATA_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{font:14px -apple-system,'Segoe UI',sans-serif;background:#151514;color:#ecebe7;display:grid;place-items:center;height:100vh;margin:0}
.box{background:#1d1d1b;border:1px solid #31302d;border-radius:10px;padding:28px 30px;width:380px}
h1{font-size:16px;margin:0 0 8px}p{color:#a19d95;margin:0 0 14px;line-height:1.45}
button{font:inherit;padding:8px 14px;border:0;border-radius:6px;background:#f0883e;color:#1d1209;font-weight:500;cursor:pointer}
</style></head><body><div class="box"><h1>Loda Tracker can't open your data</h1><p><b>%s</b></p>
<p>Your files are still in the data folder. Close this window, and send the folder's
orders.json, tags.json and settings.json to whoever helps you with Loda Tracker.</p>
<button onclick="pywebview.api.reveal()">Open data folder</button></div></body></html>"""


class DataPageApi:
    def reveal(self):
        Api.reveal_data(self)


# ---------- the API the page calls ----------
class Api:
    def __init__(self):
        self._window = None
        self.setup = {"running": False, "label": "", "fraction": 0, "detail": "", "error": None, "done": False}
        self.check = {"running": False, "lines": [], "ok": None, "started": None}
        self._check_lock = threading.Lock()
        self._auto_thread = None
        self.phone = {"open": False, "opening": False, "error": None}
        self.loda_job = {"running": False, "text": "", "error": None}  # installing Loda from a file
        self._sync = neon.Sync()
        try:
            self._page = vercel.page_version()
        except vercel.VercelError:  # only if the page's files are missing
            self._page = None
        self._phone_grace, self._stray_since = time.time() + 30, None  # phone opened by the user, with a window

    # --- startup ---
    def use_port(self, port):
        try:
            port = int(port)
        except (TypeError, ValueError):
            return "Enter a number."
        if not 1024 <= port <= 65535:
            return "Use a number between 1024 and 65535."
        if not port_free(port):
            return f"Port {port} is in use too. Try another."
        serve(port)
        store.save_settings(port=port)
        self._window.load_url(f"http://127.0.0.1:{port}/index.html?chrome={CHROME}")
        return True

    def boot(self):
        s = store.settings()
        return {"setup_done": s["setup_done"], "theme": s.get("theme", "dark"), "platform": "mac" if android.IS_MAC else "windows" if android.IS_WIN else "other"}

    # --- how checks read Loda ---
    def set_way(self, way):
        """'web' (Loda's own page) or 'phone' (the Android emulator)."""
        if way not in ("web", "phone") or (way == "web" and not lodaweb.SUPPORTED):
            return {"error": "That isn't available on this computer."}
        if self.check["running"]:
            return {"error": "A check is running. Wait for it to finish."}
        store.save_settings(way=way)
        return {"ok": True, "way": way}

    # --- setup ---
    def setup_status(self):
        st = android.status()
        st["loda_installed"] = android.loda_installed() if android.phone_running() else None
        st["phone_running"] = android.phone_running()
        st["loda_version"] = store.settings()["loda_installed"] if st["phone"] else None
        st["way"], st["web_supported"] = lodaweb.way(), lodaweb.SUPPORTED
        return st

    def hypervisor(self):
        return android.hypervisor_info()

    def recheck_hypervisor(self):
        android.recheck_hypervisor()
        return android.hypervisor_info()

    def enable_hypervisor(self):
        return {"ok": android.enable_hypervisor_platform()}

    def restart_to_firmware(self):
        return {"ok": android.restart_to_firmware()}

    def setup_install(self, accepted):
        if not accepted:
            return {"error": "Please accept the Android licences first."}
        if self.setup["running"]:
            return {"ok": True}
        self.setup.update(running=True, error=None, done=False, label="Starting", fraction=0, detail="")

        def progress(label, fraction, detail=""):
            self.setup.update(label=label, fraction=round(fraction, 3), detail=detail)

        def work():
            try:
                android.install_all(progress)
                self.setup.update(done=True)
            except Exception as e:
                self.setup.update(error=str(e))
            finally:
                self.setup.update(running=False)

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def open_setup_log(self):
        p = android.SETUP_LOG
        if not os.path.exists(p):
            return {"error": "No setup log yet."}
        if android.IS_WIN:
            subprocess.Popen(["explorer", "/select,", p])
        else:
            subprocess.Popen(["open", "-R", p])
        return {"ok": True}

    def setup_progress(self):
        return self.setup

    def open_phone(self, show=None):
        """Open the phone WITH a window so the user can install / log in / close a pop-up.
        show: "loda" opens Loda, "store" opens Loda's page in the Play Store."""
        if self.check["running"]:
            return {"error": "A check is running. Wait for it to finish."}
        if self.loda_job["running"]:
            return {"error": "Loda is being installed. Wait for it to finish."}
        if self.phone["opening"]:
            return {"ok": True}
        self.phone.update(opening=True, open=True, error=None)

        def work():
            try:
                android.stop_phone()
                serial = android.start_phone(window=True)
                if show == "loda":
                    android.launch_loda()
                elif show == "store":
                    loda.open_store(serial)
                    threading.Thread(target=self._watch_loda, daemon=True).start()
            except Exception as e:
                self.phone["error"] = str(e)
                self.setup.update(error=str(e))
            finally:
                self.phone["opening"] = False
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def close_phone(self):
        self.phone.update(open=False)
        self._phone_grace = time.time() + 60  # shutting down takes a moment; don't call it a runaway

        def work():
            self._note_loda()
            android.stop_phone()
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    # --- the Loda app: installing it, and newer versions ---
    def _note_loda(self):
        """Remember the version on the running phone."""
        try:
            serial = android.phone_serial()
            now = loda.installed(serial) if serial else None
            if now and now["name"] != store.settings()["loda_installed"]:
                store.save_settings(loda_installed=now["name"])
        except Exception as e:
            print("loda version:", type(e).__name__, flush=True)

    def _watch_loda(self):
        """While the phone is open on the Play Store: notice when Loda is installed or updated."""
        while self.phone["open"] and not self.check["running"]:
            self._note_loda()
            time.sleep(5)

    def choose_loda_file(self):
        """Ask for an APK file, check it, and install it in the background (see loda_state)."""
        if self.check["running"]:
            return {"error": "A check is running. Wait for it to finish."}
        if self.loda_job["running"] or self.phone["opening"]:
            return {"error": "The phone is busy. Try again in a minute."}
        import webview
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        path = self._window.create_file_dialog(kind, file_types=("Android app (*.apk)", "All files (*.*)"))
        if not path:
            return {"cancelled": True}
        path = path if isinstance(path, str) else path[0]
        try:
            loda.check_file(path)  # say no before starting the phone
        except loda.LodaError as e:
            return {"error": str(e)}
        with self._check_lock:
            if self.check["running"] or self.loda_job["running"]:
                return {"error": "The phone is busy. Try again in a minute."}
            self.loda_job = {"running": True, "text": "Starting the phone", "error": None}
        threading.Thread(target=self._install_loda, args=(path,), daemon=True).start()
        return {"ok": True}

    def _install_loda(self, path):
        job, mine = self.loda_job, False
        try:
            serial = android.phone_serial()
            if not serial:
                mine = True
                serial = android.start_phone(window=False)
            job["text"] = "Installing Loda"
            store.save_settings(loda_installed=loda.install(serial, path)["name"])
        except loda.LodaError as e:
            job["error"] = str(e)
        except Exception as e:
            android.log(f"install Loda: {type(e).__name__}: {e}")
            job["error"] = "Loda couldn't be installed. Try again. Details are in setup.log."
        finally:
            if mine:
                job["text"] = "Closing the phone"
                android.stop_phone()
            self._phone_grace = time.time() + 60
            job["running"] = False

    def loda_state(self):
        s = store.settings()
        update = lodaweb.way() != "web" and loda.is_newer(s["loda_newest"], s["loda_installed"])
        return {"installed": s["loda_installed"], "newest": s["loda_newest"], "update": update,
                "required": update and bool(s["loda_failed"]),
                "hidden": s["loda_not_now"] == s["loda_newest"], "job": dict(self.loda_job)}

    def loda_not_now(self):
        store.save_settings(loda_not_now=store.settings()["loda_newest"])
        return self.loda_state()

    def _notify(self, text):
        """A Windows notification from the tray icon. False if there is no icon to show it."""
        try:
            self._tray.notify(text, "Loda Tracker")
            return True
        except Exception:
            return False

    def _tell_if_required(self):
        """One notification per version, only when checks fail and Loda is out of date."""
        s = self.loda_state()
        if lodaweb.way() != "phone":
            return
        if s["required"] and store.settings()["loda_notified"] != s["newest"] and self._notify(
                f"The last check failed and Loda is out of date. Open Loda Tracker to update it to {s['newest']}."):
            store.save_settings(loda_notified=s["newest"])

    def _ask_newest(self):
        """Google's public page, at most once a day. If it can't be read, nothing happens."""
        s = store.settings()
        if lodaweb.way() == "web" or not (s["setup_done"] and s["loda_installed"]) or 0 <= time.time() - s["loda_asked"] < 86400:
            return
        store.save_settings(loda_asked=time.time())  # first, so a failure waits a day too
        new = loda.newest()
        if new:
            store.save_settings(loda_newest=new)
            self._tell_if_required()

    def _newest_loop(self):  # its own thread: a slow page never holds up a check
        while True:
            time.sleep(60)
            try:
                self._ask_newest()
            except Exception as e:
                print("loda update:", type(e).__name__, flush=True)

    def win_minimize(self):
        self._window.minimize()

    def win_toggle_max(self):
        if getattr(self, "_maxed", False):
            self._window.restore()
            self._maxed = False
            return
        if IS_WIN:
            try:  # a borderless window would cover the taskbar when maximised
                from System.Windows.Forms import Screen
                f = self._window.native
                f.MaximizedBounds = Screen.FromHandle(f.Handle).WorkingArea
            except Exception as e:
                print("max bounds:", e, flush=True)
        self._window.maximize()
        self._maxed = True

    def win_close(self):
        if _on_closing(self, self._window):
            self._quitting = True
            self._window.destroy()

    def win_resize(self, w, h):
        self._window.resize(max(900, int(w)), max(620, int(h)))

    def phone_state(self):
        running = android.phone_running()
        if not running and not self.phone["opening"]:
            self.phone["open"] = False  # closed from its own window
        # a phone nobody should be running: no check, not opened by the user, not just closing
        stray = (not self.check["running"] and not self.loda_job["running"] and not self.phone["open"] and not self.phone["opening"]
                 and time.time() > self._phone_grace and (running or android.phone_process_running()))
        if not stray:
            self._stray_since = None
        elif self._stray_since is None:
            self._stray_since = time.time()
        return dict(self.phone, running=running,
                    runaway=bool(self._stray_since and time.time() - self._stray_since > 15))

    def force_close_phone(self):
        if self.check["running"]:
            return {"error": "A check is running. Wait for it to finish."}
        if self.loda_job["running"]:
            return {"error": "Loda is being installed. Wait for it to finish."}
        ok = android.force_stop_phone()
        self._stray_since = None
        return {"ok": ok} if ok else {"error": "The phone is still running. Restart the computer to end it."}

    def finish_setup(self):
        store.save_settings(setup_done=True, way=lodaweb.way() if lodaweb.way() != "try" else None)
        return {"ok": True}

    # --- checks ---
    def run_check(self, test_unexpected=False, retries=0, done_since=None):
        """Run a check. A scheduled check tries again `retries` times; failures fixed by a retry
        are marked 'recovered' so they don't count as real errors.
        done_since: a scheduled time; no check is needed if the other device made one after it."""
        with self._check_lock:
            if self.check["running"]:
                return {"ok": True}
            if self.loda_job["running"]:
                return {"error": "Loda is being installed. Wait for it to finish, then check."}
            self.check = {"running": True, "lines": [], "ok": None, "started": time.time()}
            self.phone["open"] = False
        ways = {"try": ["web", "phone"]}.get(lodaweb.way(), [lodaweb.way()])

        def work():
            failed = []
            try:
                if store.settings().get("neon"):
                    self.check["lines"].append("getting the latest from your online copy")
                    self._sync.upload()  # never raises: without internet to Neon the check still runs
                    if done_since and (store.checked_at() or "") >= done_since:
                        self.check["lines"].append("your other device already did this check")
                        self.check["ok"] = True
                        return
                for n in range(1 + max(0, int(retries))):
                    if n:
                        self.check["lines"].append(f"--- that try failed; trying again in 30s (retry {n} of {retries}) ---")
                        time.sleep(30)
                    for way in ways:
                        if way != ways[0]:
                            self.check["lines"].append("--- Loda's web page didn't work; using the Android phone ---")
                        before = len(store.runs())
                        ok = self._attempt(way, test_unexpected)
                        r = store.runs()
                        if not ok and len(r) > before and not r[-1]["ok"]:
                            failed.append(r[-1]["id"])
                        if ok:
                            break
                    if ok:
                        if way == "web" and store.settings()["way"] is None:
                            store.save_settings(way="web")  # it works here: no need for the phone any more
                        break
                self.check["ok"] = ok
                if not test_unexpected:
                    store.save_settings(loda_failed=not ok)
                    self._tell_if_required()
                if ok and failed:
                    store.update_error_state(recovered=failed)
            except Exception as e:
                self.check["lines"].append(f"could not start the check: {e}")
                self.check["ok"] = False
            finally:
                self._phone_grace = time.time() + 60
                tidy.after_check()
                self.check["running"] = False
                self._sync.changed()

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def _attempt(self, way, test_unexpected):
        """One check, in a process of its own. Its output goes to self.check["lines"]."""
        args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
        args += ["--run-check"] + (["--test-unexpected"] if test_unexpected else [])
        # Only the worker holding check.lock may stop an existing emulator.
        kw = {"creationflags": 0x08000000} if android.IS_WIN else {}
        env = dict(android.env(), PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        p = subprocess.Popen(args + ["--way=" + way], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", env=env, **kw)
        for line in p.stdout:
            line = line.rstrip()
            if line and "Warning" not in line and "warnings.warn" not in line:
                self.check["lines"].append(line)
        return p.wait() == 0

    def check_progress(self):
        c = dict(self.check)
        c["lines"] = c["lines"][-200:]
        return c

    # --- schedule ---
    def _last_start(self):
        """When the most recent check started: a finished run, the one running now, or a scheduled attempt."""
        starts = []
        r = store.runs()
        if r:
            try:
                starts.append(datetime.strptime(r[-1]["id"], "%Y%m%d-%H%M%S"))
            except (KeyError, ValueError):
                pass
        if self.check.get("started"):
            starts.append(datetime.fromtimestamp(self.check["started"]))
        a = store.settings().get("last_auto_attempt")
        if a:
            starts.append(datetime.fromisoformat(a))
        return max(starts) if starts else None

    def _since(self, s):
        return datetime.fromisoformat(s["schedule_since"]) if s.get("schedule_since") else None

    def schedule_info(self):
        s = store.settings()
        now = datetime.now()
        times = schedule.clean_times(s.get("check_times"))
        nxt = schedule.next_slot(times, now)
        return {
            "times": times,
            "next_at": nxt.isoformat(timespec="seconds") if nxt else None,
            "missed": bool(schedule.missed(times, now, self._last_start(), self._since(s))),
            "open_at_login": autostart.enabled(),
        }

    def _auto_loop(self):
        time.sleep(15)  # let the window settle after launch
        while True:
            try:
                s = store.settings()
                user_phone = self.phone["open"] and (self.phone["opening"] or android.phone_running())
                if s.get("setup_done") and not self.check["running"] and not user_phone \
                        and not self.loda_job["running"]:
                    due = schedule.missed(s.get("check_times"), datetime.now(), self._last_start(), self._since(s))
                    if due:
                        # remember the attempt first, so a check that can't start isn't retried in a loop
                        store.save_settings(last_auto_attempt=datetime.now().isoformat(timespec="seconds"))
                        self.run_check(retries=s.get("retries", 1), done_since=due.isoformat(timespec="seconds"))
            except Exception as e:
                print("schedule error:", e)
            time.sleep(20)

    def start_auto(self):
        if not self._auto_thread:
            self._auto_thread = threading.Thread(target=self._auto_loop, daemon=True)
            self._auto_thread.start()
            threading.Thread(target=self._newest_loop, daemon=True).start()

    def set_check_times(self, times):
        times = schedule.clean_times(times)
        store.save_settings(check_times=times, schedule_since=datetime.now().isoformat(timespec="seconds"))
        return self.schedule_info()

    def set_open_at_login(self, on):
        try:
            autostart.set_enabled(bool(on))
        except Exception as e:
            return {"error": str(e)}
        return {"ok": True, "open_at_login": autostart.enabled()}

    # --- data ---
    def get_view(self):
        v = store.view()
        v["settings"] = store.settings()
        v["schedule"] = self.schedule_info()
        v["login"] = self.login_info()
        v["loda"] = self.loda_state()
        v["connectors"] = self.connectors_state()
        v["way"] = lodaweb.way()
        v["version"] = version.info()
        v["web_supported"] = lodaweb.SUPPORTED
        return v

    # --- saved Loda login ---
    def login_info(self):
        """Never includes the password, and only the end of the username."""
        saved = credentials.load()
        return {"supported": credentials.SUPPORTED, "saved": bool(saved),
                "user": "•••" + saved[0][-3:] if saved else ""}

    def save_login(self, user, password):
        try:
            credentials.save(user, password)
        except (ValueError, OSError) as e:
            return {"error": str(e)}
        self._forget_session()
        store.save_settings(login_failures=0, web_login_failures=0)
        return self.login_info()

    def clear_login(self):
        credentials.clear()
        self._forget_session()
        return self.login_info()

    def _forget_session(self):
        if not self.check["running"]:  # the browser is only there during a check
            lodaweb.forget_session()

    def save_order(self, no, name, tags, old_no=None):
        try:
            if old_no and old_no != no:
                store.delete_order(old_no)
            r = {"ok": True, "no": store.upsert_order(no, name, tags)}
            self._sync.changed()
            return r
        except (ValueError, store.DataError) as e:
            return {"error": str(e)}

    def delete_order(self, no):
        store.delete_order(no)
        self._sync.changed()
        return {"ok": True}

    def save_filter(self, f):
        store.save_settings(filter=f)
        return {"ok": True}

    def save_settings(self, changes):
        allowed = {k: v for k, v in changes.items() if k in ("theme", "retries", "keep_errors")}
        if "retries" in allowed:
            allowed["retries"] = max(0, min(3, int(allowed["retries"])))
        if "keep_errors" in allowed:
            allowed["keep_errors"] = max(5, min(100, int(allowed["keep_errors"])))
        store.save_settings(**allowed)
        if "keep_errors" in allowed:
            tidy.after_check()
        return {"ok": True}

    def errors_over(self, keep):
        """How many errors that limit would delete now."""
        return len(tidy.over(max(5, min(100, int(keep)))))

    def rename_tag(self, tag_id, name):
        try:
            store.rename_tag(tag_id, name)
            self._sync.changed()
        except (ValueError, store.DataError) as e:
            return {"error": str(e)}
        return {"ok": True}

    def set_tag_color(self, tag_id, color):
        try:
            store.set_tag_color(tag_id, color)
            self._sync.changed()
        except (ValueError, store.DataError) as e:
            return {"error": str(e)}
        return {"ok": True}

    # --- connectors (optional): nothing here runs until the user connects something ---
    def connectors_state(self):
        v = store.settings().get("vercel")
        return {"neon": self._sync.state(), "vercel": {
            "connected": bool(v), "url": v["url"] if v else None, "outdated": bool(v and self._page) and v.get("page") != self._page}}

    def look_online(self):
        """The window came to the front: did another device change something? Returns how often that happened."""
        self._sync.look()
        return self._sync.taken

    def open_site(self, name):
        import webbrowser
        webbrowser.open({"neon": "https://console.neon.tech/", "vercel": "https://vercel.com/account/tokens"}[name])

    def _connector(self, action):
        """Run a connector action. Only messages written for the user get out."""
        try:
            return action() or {"ok": True}
        except (neon.NeonError, vercel.VercelError, store.DataError) as e:
            return {"error": str(e)}
        except Exception as e:
            print("connector:", type(e).__name__, flush=True)
            return {"error": "That didn't work. Try again."}

    def neon_connect(self, text=None, choice=None):
        if choice in ("restore", "combine") and self.check["running"]:
            return {"error": "A check is running. Wait for it to finish, then connect."}
        return self._connector(lambda: self._sync.connect(text, choice))

    def neon_cancel(self):
        self._sync.cancel()

    def neon_disconnect(self, delete=False):
        return self._connector(lambda: self._sync.disconnect(bool(delete)))

    def vercel_connect(self, token, choice=None):
        """Returns {"pages": [...]} when the account already has a page made by this app: call again with
        choice "new" or the ID of the project to reuse. Nothing is changed before that."""
        def go():
            with self._sync.lock:
                if store.settings().get("vercel"):
                    raise vercel.VercelError("The sharing page is already connected.")
                dsn = self._sync.dsn()
                pages = [] if choice else vercel.find_pages(token)
                if pages:
                    return {"pages": pages}
                store.save_settings(vercel=vercel.set_up(token, dsn, None if choice in (None, "new") else choice))
            self._sync.changed()  # the backup remembers the address, for a new PC
        return self._connector(go)

    def vercel_update(self, token):
        """Put this app's page online in place of an older one. Links keep working."""
        def go():
            with self._sync.lock:
                v = store.settings().get("vercel")
                if not v:
                    raise vercel.VercelError("Connect Vercel first.")
                store.save_settings(vercel=vercel.update_page(token, v, self._sync.dsn()))
            self._sync.changed()
        return self._connector(go)

    def vercel_disconnect(self, token=None):
        """Links stop first. Deleting the project needs a token again, and is a bonus: if it fails, say so."""
        def go():
            with self._sync.lock:
                v = store.settings().get("vercel")
                if not v:
                    return None
                neon.stop_sharing(self._sync.dsn())
                store.save_settings(vercel=None)
                self._sync.changed()
                if token:
                    try:
                        vercel.delete_project(token, v["project"], v.get("team"))
                    except vercel.VercelError as e:
                        return {"ok": True, "note": f"All links are off, but the page wasn't deleted. {e} "
                                                    "You can also delete the project on vercel.com."}
        return self._connector(go)

    def list_shares(self):
        def go():
            if not store.settings().get("vercel"):
                return {"shares": []}
            return {"shares": neon.shares(self._sync.dsn())}
        return self._connector(go)

    def add_share(self, tag_ids, all_tags=False):
        def go():
            if not store.settings().get("vercel"):
                raise vercel.VercelError("Connect Vercel first.")
            with self._sync.lock:
                return {"id": neon.add_share(self._sync.dsn(), tag_ids, all_tags is True)}
        return self._connector(go)

    def end_share(self, link):
        return self._connector(lambda: neon.end_share(self._sync.dsn(), link))

    # --- errors ---
    def list_errors(self):
        """Failed runs, newest first. kind: 'failed' (every try failed) or 'recovered' (a retry fixed it)."""
        out = []
        runs_dir = os.path.join(android.DATA, "runs")
        st = store.error_state()
        for r in reversed(store.runs()):
            if r["ok"] or r["id"] in st["removed"]:
                continue
            d = os.path.join(runs_dir, r["id"])
            rep = os.path.join(d, "report.txt")
            if not os.path.exists(rep):
                continue
            text = open(rep, encoding="utf-8", errors="replace").read()
            reason = next((l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("reason:")), "")
            step = next((l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("stopped at:")), "")
            out.append({"id": r["id"], "at": r["at"], "reason": reason, "step": step,
                        "kind": "recovered" if r["id"] in st["recovered"] else "failed",
                        "seen": r["id"] in st["seen"]})
        return out

    def mark_errors_seen(self):
        store.update_error_state(seen=[e["id"] for e in self.list_errors()])
        return {"ok": True}

    def remove_errors(self, ids):
        """Remove errors from the list and delete their screenshots and logs."""
        ids = [os.path.basename(i) for i in ids]
        for i in ids:
            tidy.remove_run(i)
        store.update_error_state(removed=ids)
        return {"ok": True}

    def get_error(self, run_id):
        d = os.path.join(android.DATA, "runs", os.path.basename(run_id))
        shots = []
        for f in sorted(os.listdir(d)):
            kind = {".png": "png", ".jpg": "jpeg"}.get(os.path.splitext(f)[1])
            if kind:
                with open(os.path.join(d, f), "rb") as fh:
                    shots.append({"name": f, "data": f"data:image/{kind};base64," + base64.b64encode(fh.read()).decode()})
        return {"id": run_id, "report": open(os.path.join(d, "report.txt"), encoding="utf-8", errors="replace").read(), "shots": shots}

    def export_error(self, run_id):
        import webview
        d = os.path.join(android.DATA, "runs", os.path.basename(run_id))
        name = f"loda-tracker-error-{run_id}.zip"
        kind = getattr(getattr(webview, "FileDialog", None), "SAVE", None) or webview.SAVE_DIALOG
        dest = self._window.create_file_dialog(kind, save_filename=name,
                                              directory=os.path.expanduser("~/Downloads"))
        if not dest:
            return {"cancelled": True}
        dest = dest if isinstance(dest, str) else dest[0]
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(os.listdir(d)):
                z.write(os.path.join(d, f), f)
            info = {
                "exported_at": datetime.now().isoformat(timespec="seconds"),
                "app_platform": sys.platform,
                "machine": android.platform.machine(),
                "setup": {k: v for k, v in android.status().items() if k != "sdk_dir"},
                "recent_runs": store.runs()[-20:],
            }
            z.writestr("system-info.json", json.dumps(info, indent=2))
            for extra in (android.SETUP_LOG, APP_LOG, HANG_LOG):
                if os.path.exists(extra):
                    z.write(extra, os.path.basename(extra))
        return {"ok": True, "path": dest}

    def reveal_data(self):
        p = android.DATA
        if android.IS_MAC:
            subprocess.Popen(["open", p])
        elif android.IS_WIN:
            os.startfile(p)
        return {"ok": True}


APP_LOG = os.path.join(android.DATA, "app.log")
HANG_LOG = os.path.join(android.DATA, "hang.log")


def _start_logging(only_copy):
    """A windowed app has nowhere to print errors: send them to app.log, and crash traces too."""
    import faulthandler
    if only_copy:  # another copy would have these files open
        tidy.trim(APP_LOG)
        tidy.trim(HANG_LOG)
    f = open(APP_LOG, "a", encoding="utf-8", buffering=1, errors="replace")
    f.write(f"\n===== app started {datetime.now().isoformat(timespec='seconds')} =====\n")
    if sys.stderr is None or getattr(sys, "frozen", False):
        sys.stderr = f
        if sys.stdout is None:
            sys.stdout = f
    faulthandler.enable(file=f, all_threads=True)
    return f


def _watchdog(window):
    """If the window stops answering for 10 s, write where every thread is stuck to hang.log."""
    import faulthandler
    time.sleep(5)
    while True:
        done = threading.Event()

        def ping():
            try:
                window.evaluate_js("1")
            except Exception:
                pass
            done.set()
        threading.Thread(target=ping, daemon=True).start()
        if not done.wait(10):
            with open(HANG_LOG, "a", encoding="utf-8") as f:
                f.write(f"\n===== window not answering {datetime.now().isoformat(timespec='seconds')} =====\n")
                f.flush()
                faulthandler.dump_traceback(file=f, all_threads=True)
            done.wait(120)  # don't flood the log while it stays stuck
        time.sleep(5)


IS_WIN = sys.platform == "win32"
CHROME = "win" if IS_WIN else "mac" if sys.platform == "darwin" else "other"  # which window buttons the page draws


def _quit_requested():
    """Mac: Cmd+Q / Quit also asks the window if it may close; tell that apart from the red close button."""
    import traceback
    return any(f.name == "applicationShouldTerminate_" for f in traceback.extract_stack())


def _on_closing(api, window):
    """Closing the window keeps the app running so scheduled checks still happen.
    Windows: hide to the tray. Mac: minimise to the Dock. Returning False cancels the close."""
    if getattr(api, "_quitting", False) or not store.settings().get("setup_done"):
        return True
    if IS_WIN:
        window.hide()
        if not store.settings().get("tray_hint_shown"):
            store.save_settings(tray_hint_shown=True)
            icon = getattr(api, "_tray", None)
            if icon is not None:
                try:
                    icon.notify("Loda Tracker is still running here and checks on schedule. "
                                "Right-click this icon to quit.", "Loda Tracker")
                except Exception:
                    pass
        return False
    if _quit_requested():
        return True
    window.minimize()
    return False


def _mac_traffic_lights(window):
    """Frameless on the Mac hides the red/yellow/green buttons; bring them back inside our top bar."""
    try:
        from PyObjCTools import AppHelper

        def show():
            for b in (0, 1, 2):  # close, minimise, zoom
                window.native.standardWindowButton_(b).setHidden_(False)
        AppHelper.callAfter(show)
    except Exception as e:
        print("traffic lights:", e, flush=True)


def _show(window):
    window.show()
    try:
        window.restore()
    except Exception:
        pass


def _tray(api, window):
    """Windows system-tray icon: Open, Check now, Quit."""
    try:
        import pystray
        from PIL import Image
    except Exception as e:
        print("no tray:", e, flush=True)
        return

    def show(icon=None, item=None):
        _show(window)

    def check(icon=None, item=None):
        api.run_check()

    def quit_app(icon, item=None):
        api._quitting = True
        icon.stop()
        window.destroy()

    icon = pystray.Icon("LodaTracker", Image.open(os.path.join(UI_DIR, "icon.png")), "Loda Tracker",
                        menu=pystray.Menu(pystray.MenuItem("Open Loda Tracker", show, default=True),
                                          pystray.MenuItem("Check now", check),
                                          pystray.MenuItem("Quit", quit_app)))
    api._tray = icon
    icon.run()


def main():
    import webview
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True  # buttons in the top bar stay clickable
    problem = None
    try:
        only_copy = single.claim(at_login="--at-login" in sys.argv)
    except (store.DataError, OSError) as e:
        only_copy, problem = False, e
    _start_logging(only_copy)
    print("starting", version.text(), "platform", sys.platform, "frozen", getattr(sys, "frozen", False), flush=True)
    try:
        if problem:
            raise problem
        if not only_copy:
            print("already running", flush=True)
            return
        store.prepare()
    except (store.DataError, OSError) as e:
        print("data not opened:", e, flush=True)
        text = str(e) if isinstance(e, store.DataError) else "Loda Tracker can't write to its data folder."
        window = webview.create_window("Loda Tracker", html=DATA_PAGE % html.escape(text), js_api=DataPageApi(),
                                       width=560, height=420, background_color="#151514")
        single.watch(lambda: _show(window))
        webview.start()
        return
    api = Api()
    at_login = "--at-login" in sys.argv
    port = pick_port()
    if port:
        serve(port)
        store.save_settings(port=port)
        window = webview.create_window("Loda Tracker", f"http://127.0.0.1:{port}/index.html?chrome={CHROME}", js_api=api,
                                       frameless=True, easy_drag=False, shadow=IS_WIN,
                                       width=1180, height=800, min_size=(900, 620),
                                       background_color="#151514",
                                       # at login: Windows starts in the tray only, the Mac minimised in the Dock
                                       hidden=at_login and IS_WIN, minimized=at_login and not IS_WIN)
    else:
        window = webview.create_window("Loda Tracker", html=PORT_PAGE, js_api=api,
                                       width=520, height=420, background_color="#151514")
    api._window = window
    single.watch(lambda: _show(window))
    try:
        autostart.refresh()
    except Exception:
        pass
    api.start_auto()
    api._sync.start()

    def on_closed():
        # never leave a phone running behind a closed app (unless a check is mid-way)
        if not api.check["running"]:
            android.stop_phone(timeout=10)
    window.events.closed += on_closed
    window.events.closing += lambda: _on_closing(api, window)
    if IS_WIN:
        threading.Thread(target=_tray, args=(api, window), daemon=True).start()
    window.events.loaded += lambda: print("page loaded", flush=True)
    window.events.maximized += lambda: setattr(api, "_maxed", True)
    window.events.restored += lambda: setattr(api, "_maxed", False)
    if CHROME == "mac":
        window.events.shown += lambda: _mac_traffic_lights(window)
    threading.Thread(target=_watchdog, args=(window,), daemon=True).start()
    print("opening window on port", port, flush=True)
    webview.start()


if __name__ == "__main__":
    if "--run-check" in sys.argv:
        if sys.stdout is None:  # a windowed .exe on Windows starts without one; the app reads this pipe
            try:
                sys.stdout = sys.stderr = open(1, "w", encoding="utf-8", buffering=1, closefd=False)
            except OSError:
                sys.stdout = sys.stderr = open(os.devnull, "w")
        way = next((a[6:] for a in sys.argv if a.startswith("--way=")), None) or lodaweb.way()
        if way in ("web", "try"):
            sys.exit(lodaweb.main(test_unexpected="--test-unexpected" in sys.argv))
        import engine
        sys.exit(engine.main(window=False, test_unexpected="--test-unexpected" in sys.argv))
    main()
