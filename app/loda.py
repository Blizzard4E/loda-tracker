"""The Loda app itself: checking an APK file the user picked, installing it on the phone, and
knowing whether a newer version is out.

People give Loda Tracker their Loda password, which it types into this app. So a file is only
installed if it is Loda, signed by Loda.
"""
import hashlib, os, re, shutil, struct, urllib.request, zipfile

import android

PKG = android.LODA_PKG
CERT = "d79ef74644aa8fbd22466dcca8fe647aaf3a2294bca458b547a5ef5385d112b4"  # SHA-256, from the Play Store copy
STORE_PAGE = f"https://play.google.com/store/apps/details?id={PKG}&hl=en"
MAX_APK = 500 << 20


class LodaError(Exception):
    """Something the user should read."""


# ---------- reading an APK ----------
SIGNATURES = {0x7109871A, 0xF05368C0, 0x1B93AD61}  # signature schemes v2, v3 and v3.1


def _items(b):
    """A list in the signing block: each item has its length in front."""
    at = 0
    while at < len(b):
        n = struct.unpack_from("<I", b, at)[0]
        if at + 4 + n > len(b):
            raise ValueError
        yield b[at + 4:at + 4 + n]
        at += 4 + n


def signers(path):
    """SHA-256 of every signer's certificate, in every signature scheme the file has. Android picks the
    scheme, so all of them have to be right. This only reads: Android checks the signature on install."""
    found = set()
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        f.seek(max(0, size - 65557))
        tail = f.read()
        end = tail.rfind(b"PK\5\6")
        directory = struct.unpack_from("<I", tail, end + 16)[0]
        f.seek(directory - 24)
        n, magic = struct.unpack("<Q16s", f.read(24))
        if end < 0 or magic != b"APK Sig Block 42" or not 24 <= n <= directory - 8:
            raise ValueError
        f.seek(directory - n)
        block = f.read(n - 24)
    at = 0
    while at < len(block):
        n, scheme = struct.unpack_from("<QI", block, at)
        if n < 4 or at + 8 + n > len(block):
            raise ValueError
        if scheme in SIGNATURES:
            for signer in _items(next(_items(block[at + 12:at + 8 + n]))):
                _digests, certs = list(_items(next(_items(signer))))[:2]
                found.add(hashlib.sha256(next(_items(certs))).hexdigest())
        at += 8 + n
    return found


def manifest(path):
    """{"package", "code", "name"} from the app's (binary) AndroidManifest.xml."""
    with zipfile.ZipFile(path) as z:
        if z.getinfo("AndroidManifest.xml").file_size > 10 << 20:
            raise ValueError
        x = z.read("AndroidManifest.xml")
    at, strings, ids = struct.unpack_from("<H", x, 2)[0], [], []
    while at < len(x):
        kind, head, size = struct.unpack_from("<HHI", x, at)
        if size < 8:
            raise ValueError
        if kind == 0x0001:  # all text used in the file
            count, _styles, flags, start = struct.unpack_from("<IIII", x, at + 8)
            for off in struct.unpack_from(f"<{count}I", x, at + head):
                p = at + start + off
                if flags & 0x100:  # UTF-8: length in characters, then in bytes
                    p += 2 if x[p] & 0x80 else 1
                    n, p = (((x[p] & 0x7F) << 8) | x[p + 1], p + 2) if x[p] & 0x80 else (x[p], p + 1)
                    strings.append(x[p:p + n].decode("utf-8", "replace"))
                else:
                    n, p = struct.unpack_from("<H", x, p)[0], p + 2
                    if n & 0x8000:
                        n, p = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", x, p)[0], p + 2
                    strings.append(x[p:p + 2 * n].decode("utf-16-le", "replace"))
        elif kind == 0x0180:  # Android's own number for the first names
            ids = struct.unpack_from(f"<{(size - head) // 4}I", x, at + head)
        elif kind == 0x0102:  # the first element is <manifest>
            start, step, count = struct.unpack_from("<HHH", x, at + head + 8)
            got = {}
            for i in range(count):
                _ns, name, raw, _s, _z, kind, value = struct.unpack_from("<IIIHBBI", x, at + head + start + i * step)
                key = ids[name] if name < len(ids) else strings[name]
                got[key] = strings[value] if kind == 3 else value
            return {"package": got["package"], "code": int(got[0x0101021B]), "name": str(got.get(0x0101021C, ""))}
        at += size
    raise ValueError


def check_file(path):
    """The file's manifest() if it is Loda's own app. Anything else is refused."""
    try:
        with zipfile.ZipFile(path) as z:
            z.getinfo("AndroidManifest.xml")
        info = manifest(path)
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, zipfile.BadZipFile,
            NotImplementedError, RuntimeError):
        raise LodaError("That isn't an Android app file. Choose Loda's .apk file.") from None
    if info["package"] != PKG:
        raise LodaError("That file is a different app, not Loda. Nothing was installed.")
    try:
        found = signers(path)
    except (OSError, ValueError, StopIteration, struct.error):
        found = set()
    if found != {CERT}:
        raise LodaError("This file wasn't signed by Loda, so it may have been changed. Nothing was installed. "
                        "Use the file from your own phone or from Loda.")
    return info


# ---------- the phone ----------
def _shell(serial, *args, timeout=30):
    return android.adb("-s", serial, "shell", *args, timeout=timeout).stdout


def installed(serial):
    """{"code", "name"} of Loda on the phone, or None if it isn't there."""
    out = _shell(serial, "dumpsys", "package", PKG)
    code, name = re.search(r"\bversionCode=(\d+)", out), re.search(r"\bversionName=(\S+)", out)
    return {"code": int(code[1]), "name": name[1]} if code and name else None


def install(serial, path):
    """Install a picked file, keeping Loda's data. Returns the version now on the phone."""
    # our own copy: the file that gets checked is the file that gets installed (and adb can read its name)
    folder = os.path.join(android.DATA, "downloads")
    os.makedirs(folder, exist_ok=True)
    copy = os.path.join(folder, "loda.apk")
    try:
        try:
            if os.path.getsize(path) > MAX_APK:
                raise LodaError("That file is too big to be Loda. Nothing was installed.")
            shutil.copyfile(path, copy)
        except OSError:
            raise LodaError("The file couldn't be read. Copy it to this PC and try again.") from None
        new, old = check_file(copy), installed(serial)
        if old and new["code"] < old["code"]:
            raise LodaError(f"That file is Loda {new['name']}, older than the {old['name']} already on the phone. "
                            "Nothing was changed.")
        r = android.adb("-s", serial, "install", "-r", copy, timeout=300)
        said = r.stdout + r.stderr
        android.log(f"install Loda {new['name']}: exit {r.returncode} {said[-400:]}")
        if r.returncode or "Success" not in said:
            why = re.search(r"INSTALL_\w+", said)
            why = why[0] if why else ""
            if "STORAGE" in why:
                raise LodaError("The phone has no space left for Loda.")
            if "CERTIFICATES" in why:
                raise LodaError("Android says this file is damaged or was changed. Nothing was installed.")
            if "UPDATE_INCOMPATIBLE" in why:
                raise LodaError("The Loda on the phone comes from somewhere else, so it can't be updated with this file.")
            raise LodaError("Android didn't install the file." + (f" ({why})" if why else ""))
    finally:
        try:
            os.remove(copy)
        except OSError:
            pass
    # Android's own reading of who signed what it installed
    signed = re.findall(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}", _shell(serial, "pm", "get-app-links", PKG))
    if {s.replace(":", "").lower() for s in signed} != {CERT}:
        if not old:
            android.adb("-s", serial, "uninstall", PKG)
        raise LodaError("Android couldn't confirm that this is Loda's own app, so it wasn't kept.")
    return installed(serial)


def open_store(serial):
    """Loda's page in the Play Store on the phone."""
    _shell(serial, "am", "start", "-a", "android.intent.action.VIEW", "-d", f"market://details?id={PKG}")


# ---------- a newer version ----------
def newest():
    """The version on Google's public page, or None if it can't be read."""
    try:
        req = urllib.request.Request(STORE_PAGE, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return parse_page(r.read(8 << 20).decode("utf-8", "replace"))
    except Exception:
        return None


def parse_page(page):
    # version, then target and minimum Android: [[["7.3.3"]],[[[37]],[[[26,"8.0"]]]]]
    found = set(re.findall(r'\[\[\["(\d{1,5}(?:\.\d{1,5}){1,4})"\]\],\[\[\[\d+\]\],\[\[\[\d+,"[\d.]+"\]\]\]\]\]', page))
    return found.pop() if len(found) == 1 else None


def is_newer(new, old):
    """7.10 is newer than 7.9. Unknown versions are never newer."""
    try:
        a, b = ([int(p) for p in v.split(".")] for v in (new, old))
    except (AttributeError, ValueError):
        return False
    n = max(len(a), len(b))
    return a + [0] * (n - len(a)) > b + [0] * (n - len(b))
