"""One local ViaProxy login, never exported to web pages or pairing scripts."""
import base64
import os
from pathlib import Path
import stat
import tempfile

from . import via_helper


def desktop_path():
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "Restorer-Studio" / "via.login"
    return Path.home() / ".restorer" / "via" / "via.login"


def _dpapi(data, seal):
    # Use current-user scope without UI, through the same Win32 ABI on ARM64/x64.
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [("length", w.DWORD), ("data", c.c_void_p)]

    crypt = c.WinDLL("Crypt32.dll", use_last_error=True, winmode=0x800)
    free = c.WinDLL("Kernel32.dll", winmode=0x800).LocalFree
    free.argtypes, free.restype = [c.c_void_p], c.c_void_p
    fn = crypt.CryptProtectData if seal else crypt.CryptUnprotectData
    fn.argtypes = [c.POINTER(Blob), c.c_void_p, c.POINTER(Blob), c.c_void_p,
                   c.c_void_p, w.DWORD, c.POINTER(Blob)]
    fn.restype = w.BOOL
    buf = c.create_string_buffer(bytes(data))
    src, dest = Blob(len(data), c.addressof(buf)), Blob()
    try:
        if not fn(c.byref(src), None, None, None, None, 1, c.byref(dest)):
            raise OSError(c.get_last_error(), "Windows account store unavailable")
        return c.string_at(dest.data, dest.length)
    finally:
        c.memset(buf, 0, len(data))
        if dest.data:
            c.memset(dest.data, 0, dest.length)
            free(dest.data)


def _protect(data, seal):
    if via_helper.mobile_root:
        from java import jclass
        vault = jclass("io.litematica.restorer.LoginVault")
        encoded = base64.b64encode(data).decode("ascii")
        return base64.b64decode(str(vault.transform(encoded, seal)), validate=True)
    if os.name == "nt":
        return _dpapi(data, seal)
    return data


def _stamp(path):
    meta = path.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_size > 2**21:
        raise ValueError("Unexpected login store")
    if os.name == "posix" and (meta.st_uid != os.getuid() or meta.st_mode & 0o077):
        raise PermissionError("Insecure login store permissions")
    return meta.st_ino, meta.st_mtime_ns, meta.st_size


def _write(path, data):
    encoded = _protect(data, True)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        meta = path.parent.lstat()
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid():
            raise PermissionError("Invalid login directory")
        if meta.st_mode & 0o077:
            path.parent.chmod(0o700)
    fd, staging = tempfile.mkstemp(dir=path.parent, prefix=".via-")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(encoded)
            file.flush()
            os.fsync(file.fileno())
        os.replace(staging, path)
    finally:
        Path(staging).unlink(missing_ok=True)


class VerifiedLogin:
    """Serialize calls under the Site lock. A failed save leaves a usable local session."""
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.release()

    def release(self):
        if hasattr(self, "raw"):
            self.raw[:] = bytes(len(self.raw))
            self.raw.clear()
        self.raw = bytearray()
        self.name = ""
        self.stamp = None
        self.unavailable = False

    def clear(self):
        if self.path:
            try:
                self.path.unlink(missing_ok=True)
            except NotADirectoryError:
                pass
            except OSError:
                raise ValueError("未能清除本机 ViaProxy 登录，请检查存储权限后重试") from None
        self.release()

    def _sync(self):
        if not self.path or (self.raw and self.stamp is None):
            return
        try:
            stamp = _stamp(self.path)
            if self.stamp == stamp:
                return
            with self.path.open("rb") as file:
                raw = _protect(file.read(2**21 + 1), False)
            name = via_helper.check_profile(raw, None, "restore")
            self.release()
            self.raw[:] = raw
            self.name, self.stamp = name, stamp
        except FileNotFoundError:
            if self.raw or self.unavailable:
                self.release()
        except Exception:
            self.release()
            self.unavailable = True

    def remember(self, name, raw):
        self.release()
        self.raw[:] = raw
        self.name = name
        if self.path:
            try:
                self.name = via_helper.check_profile(raw, name, "save")
                _write(self.path, raw)
                self.stamp = _stamp(self.path)
            except Exception:
                # Do not store plaintext if the platform key store is unavailable.
                self.stamp = None

    def info(self):
        self._sync()
        if self.raw:
            return dict(name=self.name, persistent=self.stamp is not None)
        return None

    def copy_for(self, name):
        if self.info() and self.name.lower() == name.lower():
            return self.raw.copy()
        return None
