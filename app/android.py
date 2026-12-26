"""Android side of Loda Tracker: finding / installing the tools, the virtual
phone, starting and stopping it. Works on macOS and Windows."""
import hashlib, json, os, platform, re, shutil, subprocess, sys, tarfile, time, urllib.request, zipfile

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
ARM = platform.machine().lower() in ("arm64", "aarch64")

API = 35
ABI = "arm64-v8a" if ARM else "x86_64"
IMAGE = f"system-images;android-{API};google_apis_playstore;{ABI}"
AVD = "loda"
LODA_PKG = "com.anhe.loda"
REPO_XML = "https://dl.google.com/android/repository/repository2-3.xml"


def data_dir():
    if IS_MAC:
        p = os.path.expanduser("~/Library/Application Support/LodaTracker")
    elif IS_WIN:
        p = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "LodaTracker")
    else:
        p = os.path.expanduser("~/.loda-tracker")
    os.makedirs(p, exist_ok=True)
    return p


DATA = data_dir()


# ---------- where things are ----------
def _sdk_candidates():
    c = [os.path.join(DATA, "android-sdk")]
    if IS_MAC:
        c.append(os.path.expanduser("~/Library/Android/sdk"))
    if IS_WIN:
        c.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"))
    return c


def _jdk_candidates():
    c = [os.path.join(DATA, "jdk")]
    if IS_MAC:
        c.append(os.path.expanduser("~/Library/Android/jdk"))
    return c


def _java_home(jdk):
    return os.path.join(jdk, "Contents", "Home") if IS_MAC else jdk


def sdk_dir():
    """An SDK that already has the pieces we need, else our own folder."""
    for c in _sdk_candidates():
        if os.path.exists(os.path.join(c, "platform-tools")) and os.path.exists(os.path.join(c, "emulator")):
            return c
    for c in _sdk_candidates():
        if os.path.exists(os.path.join(c, "cmdline-tools", "latest")):
            return c
    return _sdk_candidates()[0]


def java_home():
    for c in _jdk_candidates():
        h = _java_home(c)
        if os.path.exists(os.path.join(h, "bin", "java.exe" if IS_WIN else "java")):
            return h
    return None


def tool(name):
    sdk = sdk_dir()
    paths = {
        "adb": os.path.join(sdk, "platform-tools", "adb.exe" if IS_WIN else "adb"),
        "emulator": os.path.join(sdk, "emulator", "emulator.exe" if IS_WIN else "emulator"),
        "sdkmanager": os.path.join(sdk, "cmdline-tools", "latest", "bin", "sdkmanager.bat" if IS_WIN else "sdkmanager"),
        "avdmanager": os.path.join(sdk, "cmdline-tools", "latest", "bin", "avdmanager.bat" if IS_WIN else "avdmanager"),
    }
    return paths[name]


def avd_home():
    return os.environ.get("ANDROID_AVD_HOME") or os.path.join(os.path.expanduser("~"), ".android", "avd")


def env():
    e = dict(os.environ)
    e["ANDROID_HOME"] = e["ANDROID_SDK_ROOT"] = sdk_dir()
    jh = java_home()
    if jh:
        e["JAVA_HOME"] = jh
    # make the automation library use the SDK's adb (two adb versions fight each other)
    e["ADBUTILS_ADB_PATH"] = tool("adb")
    return e


def apply_env():
    os.environ.update(env())


SETUP_LOG = os.path.join(DATA, "setup.log")


def log(msg):
    """Append a line to setup.log (shown in the setup error, and sent with exported errors)."""
    import time as _t
    with open(SETUP_LOG, "a", encoding="utf-8", errors="replace") as f:
        f.write(_t.strftime("%Y-%m-%d %H:%M:%S ") + msg.rstrip() + "\n")


def log_tail(n=25):
    try:
        with open(SETUP_LOG, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except OSError:
        return ""


def _bat(args):
    """Google's Windows tools are .bat files, and cmd.exe splits arguments at ';' unless they're quoted
    (so system-images;android-35;... became four packages). Quote every argument for them."""
    if not IS_WIN:
        return args
    inner = " ".join('"%s"' % str(a).replace('"', '') for a in args)
    # /s: strip only the outermost quotes, so every argument keeps its own quotes
    return 'cmd.exe /d /s /c "%s"' % inner


def _hidden():
    if IS_WIN:
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


# ---------- setup status ----------
def status():
    sdk = sdk_dir()
    s = {
        "java": java_home() is not None,
        "cmdline_tools": os.path.exists(tool("sdkmanager")),
        "platform_tools": os.path.exists(tool("adb")),
        "emulator": os.path.exists(tool("emulator")),
        "system_image": os.path.exists(os.path.join(sdk, *IMAGE.split(";"), "system.img")),
        "phone": os.path.exists(os.path.join(avd_home(), f"{AVD}.avd", "config.ini")),
    }
    # java + sdkmanager are only needed to install the other pieces
    s["tools_ready"] = all(s[k] for k in ("platform_tools", "emulator", "system_image"))
    s["sdk_dir"] = sdk
    s["hypervisor"] = hypervisor_ok()
    return s


_HYPERVISOR = {"result": None, "running": False, "reason": None, "detail": ""}


def _firmware_virtualization():
    """(hypervisor_running, firmware_enabled) from Windows itself, or (None, None) if unknown."""
    try:
        ps = ("$c=Get-CimInstance Win32_ComputerSystem; $p=Get-CimInstance Win32_Processor | Select-Object -First 1;"
              "Write-Output \"$($c.HypervisorPresent) $($p.VirtualizationFirmwareEnabled)\"")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=20, **_hidden()).stdout.strip().split()
        return out[0] == "True", out[1] == "True"
    except Exception:
        return None, None


def _check_hypervisor():
    try:
        out = subprocess.run([tool("emulator"), "-accel-check"], capture_output=True, text=True,
                             timeout=30, env=env(), **_hidden())
        text = (out.stdout + out.stderr).strip()
        log("accel-check: " + text[-400:])
        ok = "is installed and usable" in text or "accel:\n0" in text
        reason = None
        if not ok:
            running, firmware = _firmware_virtualization()
            log(f"hypervisor present: {running}, firmware virtualization: {firmware}")
            # with no hypervisor running, Windows reports the firmware switch truthfully
            reason = "bios" if (running is False and firmware is False) else "feature"
        _HYPERVISOR.update(result=ok, reason=reason, detail=text[-300:])
    except Exception as e:
        log(f"accel-check failed: {e}")
        _HYPERVISOR.update(result=True, reason=None, detail="")  # don't block setup on a check that couldn't run
    finally:
        _HYPERVISOR["running"] = False


def hypervisor_ok():
    """Windows needs the hypervisor turned on; Macs always have it.

    The check runs the emulator once, in the background; until it answers this returns None
    (unknown). It never blocks, and never starts a second emulator while one is checking."""
    if not IS_WIN or not os.path.exists(tool("emulator")):
        return True
    if _HYPERVISOR["result"] is not None or _HYPERVISOR["running"]:
        return _HYPERVISOR["result"]
    _HYPERVISOR["running"] = True
    import threading
    threading.Thread(target=_check_hypervisor, daemon=True).start()
    return None


def hypervisor_info():
    return {"ok": hypervisor_ok(), "reason": _HYPERVISOR["reason"], "detail": _HYPERVISOR["detail"]}


def recheck_hypervisor():
    if not _HYPERVISOR["running"]:
        _HYPERVISOR.update(result=None, reason=None, detail="")
    return hypervisor_ok()


def _run_as_admin(exe, params):
    """Start a program with Windows' administrator prompt. Returns False if the user said no."""
    import ctypes
    r = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
    return r > 32


def enable_hypervisor_platform():
    """Turn on the Windows Hypervisor Platform feature. DISM shows its progress in a window,
    then asks whether to restart now (the feature only works after a restart)."""
    if not IS_WIN:
        return False
    log("asking to enable Windows Hypervisor Platform")
    return _run_as_admin("dism.exe", "/Online /Enable-Feature /FeatureName:HypervisorPlatform /All")


def restart_to_firmware():
    """Restart straight into the PC's BIOS/UEFI settings (UEFI PCs only)."""
    if not IS_WIN:
        return False
    log("asking to restart into firmware settings")
    return _run_as_admin("shutdown.exe", "/r /fw /t 10")


# ---------- downloads ----------
def _download(url, dest, progress, label, expected_sha=None, algo="sha1"):
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "LodaTracker"})
    h = hashlib.new(algo)
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if total:
                progress(label, got / total)
    if expected_sha and h.hexdigest().lower() != expected_sha.lower():
        os.remove(tmp)
        raise RuntimeError(f"download of {label} was corrupted (checksum mismatch)")
    os.replace(tmp, dest)


def install_java(progress):
    os_name = "mac" if IS_MAC else "windows" if IS_WIN else "linux"
    arch = "aarch64" if ARM else "x64"
    meta_url = (f"https://api.adoptium.net/v3/assets/latest/17/hotspot?os={os_name}"
                f"&architecture={arch}&image_type=jdk&vendor=eclipse")
    req = urllib.request.Request(meta_url, headers={"User-Agent": "LodaTracker"})
    meta = json.load(urllib.request.urlopen(req, timeout=60))
    pkg = meta[0]["binary"]["package"]
    dl = os.path.join(DATA, "downloads")
    os.makedirs(dl, exist_ok=True)
    archive = os.path.join(dl, pkg["name"])
    _download(pkg["link"], archive, progress, "Java runtime", pkg.get("checksum"), "sha256")
    progress("Java runtime", 1.0, "unpacking")
    target = os.path.join(DATA, "jdk")
    shutil.rmtree(target, ignore_errors=True)
    tmp = os.path.join(DATA, "jdk-unpack")
    shutil.rmtree(tmp, ignore_errors=True)
    if archive.endswith(".zip"):
        zipfile.ZipFile(archive).extractall(tmp)
    else:
        tarfile.open(archive).extractall(tmp)
    inner = os.path.join(tmp, os.listdir(tmp)[0])
    shutil.move(inner, target)
    shutil.rmtree(tmp, ignore_errors=True)
    os.remove(archive)


def install_cmdline_tools(progress):
    xml = urllib.request.urlopen(urllib.request.Request(REPO_XML, headers={"User-Agent": "LodaTracker"}),
                                 timeout=60).read().decode()
    os_tag = "mac" if IS_MAC else "win" if IS_WIN else "linux"
    best = None
    for m in re.finditer(r"<archive>(.*?)</archive>", xml, re.S):
        block = m.group(1)
        u = re.search(rf"commandlinetools-{os_tag}-(\d+)_latest\.zip", block)
        if u:
            sha = re.search(r'<checksum type="sha1">([0-9a-f]+)</checksum>', block).group(1)
            if not best or int(u.group(1)) > best[0]:
                best = (int(u.group(1)), u.group(0), sha)
    if not best:
        raise RuntimeError("could not find Android command-line tools for this system")
    dl = os.path.join(DATA, "downloads")
    os.makedirs(dl, exist_ok=True)
    archive = os.path.join(dl, best[1])
    _download("https://dl.google.com/android/repository/" + best[1], archive, progress,
              "Android command-line tools", best[2], "sha1")
    progress("Android command-line tools", 1.0, "unpacking")
    sdk = sdk_dir()
    log(f"installing command-line tools into {sdk}")
    base = os.path.join(sdk, "cmdline-tools")
    shutil.rmtree(os.path.join(base, "latest"), ignore_errors=True)
    os.makedirs(base, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(base)
        if not IS_WIN:  # zipfile drops the executable bit
            for info in z.infolist():
                mode = info.external_attr >> 16
                if mode:
                    os.chmod(os.path.join(base, info.filename), mode)
    os.rename(os.path.join(base, "cmdline-tools"), os.path.join(base, "latest"))
    os.remove(archive)


def _sdkmanager_running():
    """Is Google's installer already running (e.g. left over from an app that was closed mid-download)?"""
    try:
        if IS_WIN:
            ps = ("Get-CimInstance Win32_Process -Filter \"Name='java.exe'\" | "
                  "Where-Object { $_.CommandLine -match 'sdkmanager|SdkManagerCli|android-sdk' } | "
                  "Measure-Object | Select-Object -ExpandProperty Count")
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                                 timeout=20, **_hidden()).stdout.strip()
            return out.isdigit() and int(out) > 0
        return subprocess.run(["pgrep", "-f", "sdkmanager|SdkManagerCli"], capture_output=True).returncode == 0
    except Exception:
        return False


def _dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _gb(n):
    return f"{n / 1e9:.2f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


def _image_download_size():
    try:
        x = urllib.request.urlopen(urllib.request.Request(
            "https://dl.google.com/android/repository/sys-img/google_apis_playstore/sys-img2-3.xml",
            headers={"User-Agent": "LodaTracker"}), timeout=30).read().decode()
        m = re.search(r'<remotePackage path="%s">(.*?)</remotePackage>' % re.escape(IMAGE), x, re.S)
        return int(re.search(r"<size>(\d+)</size>", m.group(1)).group(1))
    except Exception:
        return int(1.8e9)


class _ProgressWatcher:
    """Google's newer installer prints no progress when it isn't in a terminal, so measure it:
    the download growing in the SDK's temp folders, then the image folder filling up."""
    UNPACKED = 2.4e9

    def __init__(self, sdk, progress, label):
        self.sdk, self.progress, self.label = sdk, progress, label
        self.last_printed = 0.0  # when sdkmanager last printed a percentage itself
        self.stop = False
        self.expected = _image_download_size()
        self.image_dir = os.path.join(sdk, *IMAGE.split(";"))
        self.base = _dir_size(sdk)
        self.t0 = time.time()

    def run(self):
        last_log = 0
        while not self.stop:
            time.sleep(2)
            if time.time() - self.last_printed < 6:
                continue
            temp = sum(_dir_size(os.path.join(self.sdk, d)) for d in (".temp", ".downloadIntermediates"))
            unpacked = _dir_size(self.image_dir) if os.path.exists(self.image_dir) else 0
            grown = max(0, _dir_size(self.sdk) - self.base) if not (temp or unpacked) else 0
            if unpacked:
                f, detail = 0.85 + 0.15 * min(unpacked / self.UNPACKED, 0.99), f"Unpacking phone image · {_gb(unpacked)}"
            elif temp or grown:
                got = temp or grown
                f, detail = 0.85 * min(got / self.expected, 0.99), f"Downloading phone image · {_gb(got)} of {_gb(self.expected)}"
            else:
                waited = int(time.time() - self.t0)
                f, detail = 0.0, f"Connecting to Google… ({waited}s)"
            self.progress(self.label, f, detail)
            if time.time() - last_log > 30:
                log(f"progress: {detail}")
                last_log = time.time()


def install_sdk_packages(progress):
    """emulator, platform-tools and the phone image, via Google's sdkmanager."""
    e = env()
    sdk = sdk_dir()
    sm = tool("sdkmanager")
    root = f"--sdk_root={sdk}"
    log(f"sdk: {sdk}  image: {IMAGE}  machine: {platform.machine()}")
    # an installer left running by an earlier, closed copy of the app: let it finish first
    if _sdkmanager_running():
        log("an earlier Android install is still running; waiting for it")
        t0 = time.time()
        while _sdkmanager_running():
            progress("Android emulator and phone image", 0.0,
                     f"Finishing an earlier download first… ({int(time.time() - t0) // 60} min)")
            time.sleep(10)
        log("earlier install finished")
    # the user ticked "I accept" in step 1: confirm Google's licence prompts
    r = subprocess.run(_bat([sm, root, "--licenses"]), input="y\n" * 40, text=True, capture_output=True,
                       env=e, **_hidden())
    log("licences: exit %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-1500:]))
    wanted = []
    s = status()
    if not s["platform_tools"]:
        wanted.append("platform-tools")
    if not s["emulator"]:
        wanted.append("emulator")
    if not s["system_image"]:
        wanted.append(IMAGE)
    if not wanted:
        return
    log("installing: " + ", ".join(wanted))
    p = subprocess.Popen(_bat([sm, root, "--install", *wanted]), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.PIPE, env=e, **_hidden())
    p.stdin.write(b"y\n" * 20)
    p.stdin.close()
    buf, label = b"", "Android emulator and phone image"
    last_pct = None
    watcher = _ProgressWatcher(sdk, progress, label)
    import threading
    threading.Thread(target=watcher.run, daemon=True).start()
    while True:
        ch = p.stdout.read(1)
        if not ch:
            break
        if ch in (b"\r", b"\n"):
            line = buf.decode(errors="ignore").strip()
            buf = b""
            if not line:
                continue
            m = re.search(r"(\d+)%", line)
            what = re.search(r"(Downloading|Unzipping|Installing)\s+([^\[]+)", line)
            if m:
                watcher.last_printed = time.time()
                progress(label, int(m.group(1)) / 100,
                         (what.group(1) + " " + what.group(2).strip()[:40]) if what else "")
                if m.group(1) != last_pct and int(m.group(1)) % 25 == 0:
                    log("sdkmanager: " + line[:200])
                last_pct = m.group(1)
            else:
                log("sdkmanager: " + line[:300])
        else:
            buf += ch
    code = p.wait()
    watcher.stop = True
    log(f"sdkmanager exit {code}")
    s = status()
    missing = [n for n, k in (("platform-tools", "platform_tools"), ("emulator", "emulator"),
                              ("phone image", "system_image")) if not s[k]]
    if missing:
        hint = ""
        install_lines = [l for l in log_tail(120).splitlines() if "sdkmanager:" in l]
        text = "\n".join(install_lines).lower()
        if "not accepted" in text or "skipping following packages" in text:
            hint = " Google's licence wasn't accepted for it."
        elif "not found" in text:
            hint = " Google's installer couldn't find the package name."
        elif "no space" in text or "not enough space" in text or "disk" in text:
            hint = " The disk ran out of space (it needs about 8 GB free)."
        elif "failed" in text or "error" in text or "exception" in text:
            bad = [l.split("sdkmanager:", 1)[1].strip() for l in install_lines
                   if any(w in l.lower() for w in ("failed", "error", "exception"))]
            hint = " Google's installer said: " + bad[-1][:160]
        raise RuntimeError(f"Android didn't install: {', '.join(missing)}.{hint} Details are in setup.log.")


PHONE_CONFIG = {
    "PlayStore.enabled": "true", "avd.ini.encoding": "UTF-8", "disk.dataPartition.size": "6G",
    "fastboot.forceColdBoot": "yes", "hw.accelerometer": "yes", "hw.audioInput": "yes", "hw.battery": "yes",
    "hw.camera.back": "none", "hw.camera.front": "none", "hw.dPad": "no", "hw.device.manufacturer": "Google",
    "hw.device.name": "pixel_6", "hw.gps": "yes", "hw.gpu.enabled": "yes", "hw.gpu.mode": "auto",
    "hw.initialOrientation": "portrait", "hw.keyboard": "yes", "hw.lcd.density": "420", "hw.lcd.height": "2400",
    "hw.lcd.width": "1080", "hw.mainKeys": "no", "hw.ramSize": "3072", "hw.sdCard": "yes",
    "hw.sensors.orientation": "yes", "hw.sensors.proximity": "yes", "hw.trackBall": "no",
    "sdcard.size": "512M", "showDeviceFrame": "no", "tag.display": "Google Play",
    "tag.id": "google_apis_playstore", "vm.heapSize": "228M",
}


def _write_phone_files():
    """Create the virtual phone by writing its two files, the same ones avdmanager writes."""
    home = avd_home()
    d = os.path.join(home, f"{AVD}.avd")
    os.makedirs(d, exist_ok=True)
    cfg = dict(PHONE_CONFIG)
    cfg.update({
        "AvdId": AVD, "avd.name": AVD, "abi.type": ABI, "hw.cpu.arch": "arm64" if ARM else "x86_64",
        "hw.cpu.ncore": "4", "image.sysdir.1": "system-images/android-%d/google_apis_playstore/%s/" % (API, ABI),
        "target": f"android-{API}",
    })
    with open(os.path.join(d, "config.ini"), "w", encoding="utf-8") as f:
        f.write("".join(f"{k}={v}\n" for k, v in sorted(cfg.items())))
    with open(os.path.join(home, f"{AVD}.ini"), "w", encoding="utf-8") as f:
        f.write(f"avd.ini.encoding=UTF-8\npath={d}\npath.rel=avd/{AVD}.avd\ntarget=android-{API}\n")


def create_phone(progress):
    progress("Virtual phone", 0.2, "creating")
    if os.path.exists(os.path.join(avd_home(), f"{AVD}.avd", "config.ini")):
        progress("Virtual phone", 1.0, "already exists")
        return
    sdk = sdk_dir()
    img = os.path.join(sdk, *IMAGE.split(";"))
    if not os.path.exists(os.path.join(img, "system.img")):
        raise RuntimeError(f"The Android phone image is missing from {img}. Details are in setup.log.")
    os.makedirs(avd_home(), exist_ok=True)
    r = subprocess.run(_bat([tool("avdmanager"), "create", "avd", "-n", AVD, "-k", IMAGE, "-d", "pixel_6"]),
                       input="no\n", text=True, capture_output=True, env=env(), **_hidden())
    log("avdmanager: exit %s\n%s" % (r.returncode, (r.stdout + r.stderr)[-1500:]))
    cfg = os.path.join(avd_home(), f"{AVD}.avd", "config.ini")
    if r.returncode != 0 or not os.path.exists(cfg):
        # avdmanager sometimes can't see an image that is there; write the phone's files ourselves
        log("avdmanager failed, writing the phone files directly")
        _write_phone_files()
    lines = [l for l in open(cfg, encoding="utf-8").read().splitlines()
             if not l.startswith(("hw.ramSize=", "hw.keyboard=", "disk.dataPartition.path="))]
    lines += ["hw.ramSize=3072", "hw.keyboard=yes"]
    open(cfg, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    log("phone created: " + cfg)
    progress("Virtual phone", 1.0, "created")


def install_all(progress):
    """Installs whatever is missing. progress(label, fraction, detail='')"""
    s = status()
    log("setup started: " + json.dumps({k: v for k, v in s.items()}))
    if IS_WIN and ARM:
        raise RuntimeError("Windows on ARM isn't supported: the Android emulator doesn't run there.")
    if s["tools_ready"] and s["phone"]:
        return
    # Google's installers (sdkmanager / avdmanager) need Java and the command-line tools
    if not s["java"]:
        install_java(progress)
    if not s["cmdline_tools"]:
        install_cmdline_tools(progress)
    if not s["tools_ready"]:
        install_sdk_packages(progress)
    create_phone(progress)


# ---------- the phone ----------
def adb(*args, timeout=30):
    return subprocess.run([tool("adb"), *args], capture_output=True, text=True, timeout=timeout,
                          env=env(), **_hidden())


def phone_serial():
    """Find our AVD by name. A USB phone or a different AVD may be online first."""
    devices = adb("devices", timeout=10)
    for line in devices.stdout.splitlines():
        fields = line.split()
        if len(fields) < 2 or not re.fullmatch(r"emulator-\d+", fields[0]) or fields[1] != "device":
            continue
        serial = fields[0]
        try:
            name = adb("-s", serial, "emu", "avd", "name", timeout=5)
        except subprocess.TimeoutExpired:
            continue
        if name.returncode == 0 and name.stdout.partition("\n")[0].strip() == AVD:
            return serial
    return None


def phone_running():
    try:
        return phone_serial() is not None
    except (OSError, subprocess.SubprocessError):
        return False


def start_phone(window, log_path=None, timeout=240):
    args = [tool("emulator"), "-avd", AVD, "-no-boot-anim", "-no-snapshot-load"]
    if not window:
        args += ["-no-window", "-no-audio"]
    # Windows: a hidden console (CREATE_NO_WINDOW) that qemu inherits. With no console at all
    # (DETACHED_PROCESS), Windows opened a visible terminal for qemu-system-x86_64-headless.exe.
    kw = {"creationflags": 0x08000000 | 0x00000200} if IS_WIN else {"start_new_session": True}
    with open(log_path or os.path.join(DATA, "emulator.log"), "w", encoding="utf-8", errors="replace") as output:
        proc = subprocess.Popen(args, stdout=output, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env(), **kw)
    end = time.monotonic() + timeout
    adb("start-server")
    while time.monotonic() < end:
        if proc.poll() not in (None, 0):
            raise RuntimeError(f"{AVD} emulator exited during startup (code {proc.returncode}). See emulator.log.")
        try:
            serial = phone_serial()
            if serial and adb("-s", serial, "shell", "getprop", "sys.boot_completed", timeout=10).stdout.strip() == "1":
                time.sleep(8)  # boot flag goes up a little before storage/services are ready
                if phone_serial() == serial:
                    return serial
        except subprocess.TimeoutExpired:
            pass
        time.sleep(2)
    raise RuntimeError(f"ADB did not see the {AVD} emulator finish booting within {timeout}s. See emulator.log.")


def _ps(script):
    return subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30, creationflags=0x08000000)


# Even if ADB is offline, identify the AVD from the emulator's launch arguments.
_WIN_PHONE = (
    "Get-CimInstance Win32_Process -Filter \"Name LIKE 'qemu-system%' OR Name='emulator.exe'\" | "
    f"Where-Object {{ $_.CommandLine -cmatch '\\s-avd\\s+\"?{re.escape(AVD)}\"?(\\s|$)' }}"
)
_UNIX_PHONE = r"qemu-system.*[[:space:]]-avd[[:space:]]+" + re.escape(AVD) + r"([[:space:]]|$)"


def phone_process_running():
    """The phone engine (qemu) is running, even if adb can't see it (hung)."""
    try:
        if IS_WIN:
            return bool(_ps(_WIN_PHONE + " | Select-Object -ExpandProperty ProcessId").stdout.strip())
        return subprocess.run(["pgrep", "-f", _UNIX_PHONE], capture_output=True).returncode == 0
    except Exception:
        return phone_running()


def force_stop_phone():
    """Ends a phone (and a check process) left behind, e.g. after the app was closed mid-check."""
    try:
        stop_phone(timeout=15)
    except Exception:
        pass
    try:
        if IS_WIN:
            _ps("Get-CimInstance Win32_Process -Filter \"Name='Loda Tracker.exe'\" | "
                "Where-Object { $_.CommandLine -like '*--run-check*' } | "
                "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
            _ps(_WIN_PHONE + " | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
        else:
            subprocess.run(["pkill", "-f", r"Loda Tracker.*[[:space:]]--run-check"], capture_output=True)
            if phone_process_running():
                subprocess.run(["pkill", "-9", "-f", _UNIX_PHONE], capture_output=True)
    except Exception as e:
        log(f"force stop: {e}")
    try:
        os.remove(os.path.join(DATA, "check.lock"))
    except OSError:
        pass
    time.sleep(2)
    return not phone_process_running()


def launch_loda():
    """Open Loda on the phone (as if tapping its icon)."""
    serial = phone_serial()
    if not serial:
        raise RuntimeError(f"The {AVD} emulator is not connected.")
    adb("-s", serial, "shell", "monkey", "-p", LODA_PKG, "-c", "android.intent.category.LAUNCHER", "1")


def stop_phone(timeout=40):
    try:
        serial = phone_serial()
        if not serial:
            return
        # "emu kill" is like pulling the battery: write Loda's login to disk first
        adb("-s", serial, "shell", "sync")
        adb("-s", serial, "emu", "kill")
    except (OSError, subprocess.SubprocessError):
        return
    end = time.time() + timeout
    while time.time() < end and phone_running():
        time.sleep(1)


def loda_installed():
    try:
        serial = phone_serial()
        return bool(serial and LODA_PKG in adb("-s", serial, "shell", "pm", "list", "packages", LODA_PKG).stdout)
    except Exception:
        return False
