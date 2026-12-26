"""The saved Loda login, encrypted by Windows (DPAPI): only this Windows user on this PC can read it.

The password never goes to the page, the logs or settings.json.
"""
import ctypes, json, os, sys

import android

PATH = os.path.join(android.DATA, "login.bin")
SUPPORTED = sys.platform == "win32"  # ponytail: Windows only, use the Keychain if the Mac app needs this


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(name, raw):
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(raw, len(raw))
    src, out = _Blob(len(raw), ctypes.addressof(buf)), _Blob()
    # 1 = CRYPTPROTECT_UI_FORBIDDEN
    if not getattr(crypt32, name)(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), "Windows could not encrypt or decrypt the saved login")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(out.data)


def save(user, password):
    if not SUPPORTED:
        raise ValueError("Saving the login is only available on Windows.")
    user = (user or "").strip()
    if not user or not password:
        raise ValueError("Enter both your phone number and password.")
    data = _dpapi("CryptProtectData", json.dumps([user, password]).encode("utf-8"))
    tmp = PATH + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, PATH)


def load():
    """(user, password), or None when nothing usable is saved."""
    if not SUPPORTED:
        return None
    try:
        with open(PATH, "rb") as f:
            user, password = json.loads(_dpapi("CryptUnprotectData", f.read()))
        return user, password
    except (OSError, ValueError):
        return None


def clear():
    try:
        os.remove(PATH)
    except FileNotFoundError:
        pass
