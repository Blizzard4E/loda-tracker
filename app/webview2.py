"""A hidden Microsoft Edge WebView2 for lodaweb.py (Windows only).

It lives on a window outside every screen, without a taskbar button and without taking the focus. It is
driven with DevTools calls inside this process, so no debugging port is open.
"""
import ctypes, json, os, subprocess, threading, time
from ctypes import wintypes

FLAGS = [  # keep a page nobody sees running at full speed
    "--disable-features=CalculateNativeWinOcclusion,ElasticOverscroll,msSmartScreenProtection",
    "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling", "--disable-background-networking", "--disable-gpu",
]

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
kernel32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


class _Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD),
                ("min_set", ctypes.c_size_t), ("max_set", ctypes.c_size_t), ("processes", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD), ("scheduling", wintypes.DWORD),
                ("io", ctypes.c_uint64 * 6), ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


_job = None


def end_together():
    """Put this process and everything it starts in a job that Windows ends as a whole when this process
    ends, also after a crash. The handle stays open until then."""
    global _job
    if _job:
        return
    job, limits = kernel32.CreateJobObjectW(None, None), _Limits()
    limits.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (job and kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())):
        raise RuntimeError(f"Windows could not tie the browser to this check (error {ctypes.get_last_error()})")
    _job = job


class Browser:
    def __init__(self, profile, flags):
        self._ready, self._ended, self._error, self._dead = threading.Event(), threading.Event(), None, None
        self._process = None
        self._thread = threading.Thread(target=self._start, args=(profile, FLAGS + flags), daemon=True)
        self._thread.start()
        if not self._ready.wait(45):
            raise RuntimeError("the hidden browser did not start within 45 s")
        if self._error:
            raise RuntimeError(f"the hidden browser did not start: {self._error}")

    def _start(self, profile, flags):
        try:
            from webview.util import interop_dll_path
            import clr
            for name in ("System.Windows.Forms", "System.Drawing", "System.Threading"):
                clr.AddReference(name)
            clr.AddReference(interop_dll_path("Microsoft.Web.WebView2.Core.dll"))
            clr.AddReference(interop_dll_path("Microsoft.Web.WebView2.WinForms.dll"))
            for p in ("win-arm64", "win-x64", "win-x86"):
                os.environ["Path"] += ";" + interop_dll_path(p)
            from System.Threading import ApartmentState, Thread, ThreadStart

            def run():
                try:
                    self._window(profile, flags)
                except Exception as e:
                    self._error = f"{type(e).__name__}: {e}"
                    self._ready.set()
                self._ended.set()
            t = Thread(ThreadStart(run))
            t.SetApartmentState(ApartmentState.STA)  # WebView2 needs one, with a message loop
            t.IsBackground = True
            t.Start()
        except Exception as e:
            self._error = f"{type(e).__name__}: {e}"
            self._ready.set()

    def _window(self, profile, flags):
        import System.Windows.Forms as WinForms
        from System.Drawing import Point, Size
        from System.Threading.Tasks import TaskScheduler
        from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2

        form = self._form = WinForms.Form()
        form.FormBorderStyle = getattr(WinForms.FormBorderStyle, "None")
        form.ShowInTaskbar = False
        form.StartPosition = WinForms.FormStartPosition.Manual
        screens = WinForms.SystemInformation.VirtualScreen
        form.Location = Point(screens.Right + 5000, screens.Bottom + 5000)
        form.ClientSize = Size(412, 915)

        props = CoreWebView2CreationProperties()
        props.UserDataFolder = profile
        props.Language = "en-US"  # the Loda script reads the English page
        props.AdditionalBrowserArguments = " ".join(f'"{f}"' if " " in f else f for f in flags)
        view = self._view = WebView2()
        view.CreationProperties = props
        view.Dock = WinForms.DockStyle.Fill
        form.Controls.Add(view)

        def ready(sender, args):
            if not args.IsSuccess:
                self._error = str(args.InitializationException.Message)
                self._ready.set()
                return
            core = self._core = view.CoreWebView2
            self._scheduler = TaskScheduler.FromCurrentSynchronizationContext()
            self._process = kernel32.OpenProcess(0x00100001, False, core.BrowserProcessId)  # wait, terminate
            self._pid = core.BrowserProcessId
            s = core.Settings
            s.AreDefaultScriptDialogsEnabled = s.AreDevToolsEnabled = s.AreDefaultContextMenusEnabled = False
            s.IsPasswordAutosaveEnabled = s.IsGeneralAutofillEnabled = False
            core.NewWindowRequested += lambda _, a: a.set_Handled(True)
            core.DownloadStarting += lambda _, a: a.set_Cancel(True)
            core.ProcessFailed += self._failed
            self._ready.set()

        view.CoreWebView2InitializationCompleted += ready
        handle = form.Handle.ToInt64()
        # not in Alt+Tab, never active
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        user32.GetWindowLongPtrW.argtypes, user32.GetWindowLongPtrW.restype = [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t
        user32.SetWindowLongPtrW(handle, -20, user32.GetWindowLongPtrW(handle, -20) | 0x08000080)
        user32.ShowWindow(wintypes.HWND(handle), 4)  # SW_SHOWNOACTIVATE
        view.EnsureCoreWebView2Async(None)
        WinForms.Application.Run()

    def _failed(self, sender, args):
        self._dead = str(args.ProcessFailedKind)

    def _on_ui(self, action):
        from System import Action
        self._form.BeginInvoke(Action(action))

    def cdp(self, method, params=None, timeout=20):
        if self._dead:
            raise RuntimeError(f"the hidden browser stopped working ({self._dead})")
        from System import Action, String
        from System.Threading.Tasks import Task
        done, box = threading.Event(), {}

        def finish(task):
            if task.IsFaulted:
                box["error"] = str(task.Exception.InnerException.Message)
            else:
                box["result"] = str(task.Result)
            done.set()

        def call():
            try:
                self._core.CallDevToolsProtocolMethodAsync(method, json.dumps(params or {})).ContinueWith(
                    Action[Task[String]](finish), self._scheduler)
            except Exception as e:
                box["error"] = type(e).__name__
                done.set()
        self._on_ui(call)
        if not done.wait(timeout):
            raise RuntimeError(f"the hidden browser did not answer ({self._dead or method})")
        if "error" in box:
            raise RuntimeError(f"{method}: {box['error']}")
        return json.loads(box["result"])

    def peak_mb(self):
        """The most memory this process and its browser had reserved together."""
        limits = _Limits()
        if not (_job and kernel32.QueryInformationJobObject(_job, 9, ctypes.byref(limits), ctypes.sizeof(limits), None)):
            return "?"
        return limits.peak_job // 2**20

    def close(self):
        """End the browser and wait until it is gone. True if it ended by itself."""
        def end():
            import System.Windows.Forms as WinForms
            try:
                self._view.Dispose()
                self._form.Dispose()
            finally:
                WinForms.Application.ExitThread()
        try:
            self._on_ui(end)
            self._ended.wait(5)
        except Exception:
            pass
        if not self._process:
            return True
        gone = kernel32.WaitForSingleObject(self._process, 5000) == 0
        if not gone:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self._pid)], capture_output=True,
                           creationflags=0x08000000, timeout=15)
            kernel32.WaitForSingleObject(self._process, 5000)
        kernel32.CloseHandle(self._process)
        self._process = None
        time.sleep(0.2)  # its last files are let go
        return gone
