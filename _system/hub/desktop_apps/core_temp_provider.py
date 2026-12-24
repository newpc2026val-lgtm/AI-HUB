"""Optional ALCPU feed: a user-created same-session mapping, never a device or writer.

https://www.alcpu.com/CoreTemp/developers.html (CoreTempSharedDataEx v2)
The mapping has no authenticated writer ID or clock. Match reviewed live process,
display the published values without inferring measurement time or author identity.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from ctypes import wintypes as w
import ctypes as c
import hashlib
import math
import os
from pathlib import Path
import struct


APP = "Core Temp.exe"
MAPPING = r"Local\CoreTempMappingObjectEx"
SIZE = 4740
REVIEWED_SHA256 = "2b71f05ae03993012d11434997ffd420794ad55e7c70268c4b9295fab0a71e54"
REVIEWED_VERSION = "1.21.0.207"  # Authenticode Valid (ALCPU), live on Ryzen 5 3600
MODEL_NAMES = {"amd ryzen 5 3600", "amd ryzen 5 3600 6-core processor"}
HELPER = "hubcpusensors.exe"
# These are only safe launch guards, not claims to inventory every sensor app.
OTHER_PREFIXES = ("hwinf", "librehardwaremonitor", "openhardwaremonitor", "hwmonitor",
                  "amdryzenmaster", "aida64", "argusmonitor", "speccy", "throttlestop",
                  "cpuz", "cpu-z", "hubcpusensors")
SOURCE = "ALCPU Core Temp 1.21"


def parse_snapshot(data: bytes, cpu: str, core_count: int) -> tuple[float, ...] | None:
    """Decode only the verified one-socket 3600 layout; no package/CCD inference."""
    if len(data) != SIZE or cpu.casefold() not in MODEL_NAMES or core_count != 6:
        return None
    cores, sockets = struct.unpack_from("<II", data, 1536)
    f, delta, tdp, power = data[2684:2688]
    if (cores, sockets) != (6, 1) or struct.unpack_from("<I", data, 2688)[0] != 2:
        return None
    if f not in (0, 1) or delta != 0 or tdp not in (0, 1) or power not in (0, 1):
        return None
    name = data[2584:2684].split(b"\0", 1)[0].decode("ascii", "replace")
    if " ".join(name.casefold().split()) not in MODEL_NAMES:
        return None
    values = struct.unpack_from("<6f", data, 1544)
    if f:
        values = tuple((value - 32.0) * (5.0 / 9.0) for value in values)
    if not all(math.isfinite(value) and 0.0 < value <= 120.0 for value in values):
        return None
    return values


class Feed:
    """One worker. Retain no mapping, proc handles or measurements across absence."""
    def __init__(self, platform=None):
        self.platform = platform
        self.generation = 0
        self.reset()

    def reset(self):
        self.identity = None

    def read(self, cpu, core_count, *, ready=True):
        if not ready or cpu.casefold() not in MODEL_NAMES or core_count != 6:
            self.reset()
            return ("switching" if not ready else "unsupported"), None
        try:
            if self.platform is None:
                self.platform = WindowsCoreTemp()
            with self.platform.open_frame() as (identity, data, state):
                if state != "candidate":
                    self.reset()
                    return state, None
                values = parse_snapshot(data, cpu, core_count)
        except (OSError, ValueError, AttributeError, TypeError, RuntimeError):
            self.reset()
            return "unverified", None
        if values is None:
            self.reset()
            return "invalid", None
        # There is no producer timestamp or sequence in the documented map.
        # Equal channels and long steady plateaus are valid observations. This
        # is a display-only snapshot, never an assertion of sample freshness.
        if self.identity != identity:
            self.identity = identity
            self.generation += 1
        return "snapshot", tuple(round(value, 1) for value in values)


class _Entry(c.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
                ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                ("parent", w.DWORD), ("base", w.LONG), ("flags", w.DWORD),
                ("exe", w.WCHAR * 260)]


class WindowsCoreTemp:
    """Limited Win32 queries; use only trusted system DLLs and read-only handles."""
    def __init__(self):
        if os.name != "nt":
            raise OSError("Windows required")
        from .sensor_consent import _dll, _fn
        k = self.kernel = _dll("kernel32")
        self.fn = _fn
        self.close = _fn(k, "CloseHandle", w.BOOL, (w.HANDLE,))
        self.snapshot = _fn(k, "CreateToolhelp32Snapshot", w.HANDLE, (w.DWORD, w.DWORD))
        self.first = _fn(k, "Process32FirstW", w.BOOL, (w.HANDLE, c.POINTER(_Entry)))
        self.step = _fn(k, "Process32NextW", w.BOOL, (w.HANDLE, c.POINTER(_Entry)))
        self.session = _fn(k, "ProcessIdToSessionId", w.BOOL, (w.DWORD, c.POINTER(w.DWORD)))
        self.process = _fn(k, "OpenProcess", w.HANDLE, (w.DWORD, w.BOOL, w.DWORD))
        self.path = _fn(k, "QueryFullProcessImageNameW", w.BOOL,
                        (w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)))
        self.times = _fn(k, "GetProcessTimes", w.BOOL, (w.HANDLE,) + (c.POINTER(w.FILETIME),) * 4)
        self.exit_code = _fn(k, "GetExitCodeProcess", w.BOOL, (w.HANDLE, c.POINTER(w.DWORD)))
        self.open_map = _fn(k, "OpenFileMappingW", w.HANDLE, (w.DWORD, w.BOOL, w.LPCWSTR))
        self.view = _fn(k, "MapViewOfFile", c.c_void_p,
                        (w.HANDLE, w.DWORD, w.DWORD, w.DWORD, c.c_size_t))
        self.unmap = _fn(k, "UnmapViewOfFile", w.BOOL, (c.c_void_p,))
        shell = _dll("shell32")
        self.program_files = _fn(shell, "SHGetFolderPathW", w.LONG,
                                 (w.HWND, c.c_int, w.HANDLE, w.DWORD, w.LPWSTR))
        self.read_file = _fn(k, "ReadFile", w.BOOL,
                             (w.HANDLE, c.c_void_p, w.DWORD, c.POINTER(w.DWORD), c.c_void_p))
        self.digest_key = None

    def peers(self, *, include_hub=True):
        """Only look at known monitor image names; callers never use a process command line."""
        h = self.snapshot(2, 0)
        if h in (None, 0, c.c_void_p(-1).value):
            raise OSError("monitor enumeration unavailable")
        try:
            e = _Entry()
            e.size = c.sizeof(e)
            if not self.first(h, c.byref(e)):
                raise OSError("no monitor enumeration")
            core = []
            competing = False
            while True:
                name = e.exe.casefold()
                if name == APP.casefold() or name == "coretemp.exe":
                    core.append((int(e.pid), name))
                elif (include_hub or name != HELPER) and (name.startswith(OTHER_PREFIXES) or name == HELPER):
                    competing = True
                if not self.step(h, c.byref(e)):
                    if c.get_last_error() != 18:
                        raise OSError("partial monitor enumeration")
                    break
            return core, competing
        finally:
            self.close(h)

    def pid_session(self, pid):
        value = w.DWORD()
        if not self.session(pid, c.byref(value)):
            raise OSError("monitor session unavailable")
        return value.value

    def _alive(self, process):
        status = w.DWORD()
        return bool(self.exit_code(process, c.byref(status)) and status.value == 259)

    def _digest(self, handle):
        raw = c.create_string_buffer(65_536)
        got = w.DWORD()
        sha = hashlib.sha256()
        amount = 0
        while True:
            if not self.read_file(handle, raw, len(raw), c.byref(got), None):
                raise OSError("monitor image unreadable")
            amount += got.value
            if amount > 6_000_000:
                raise OSError("monitor image unexpected size")
            if not got.value:
                return sha.hexdigest()
            sha.update(raw.raw[:got.value])

    @contextmanager
    def open_frame(self):
        from .sensor_consent import _open
        running, competing = self.peers()
        if competing or len(running) > 1:
            yield None, b"", "busy"
            return
        if not running:
            yield None, b"", "offline"
            return
        pid, name = running[0]
        if name != APP.casefold() or self.pid_session(pid) != self.pid_session(os.getpid()):
            yield None, b"", "unverified"
            return
        h = self.process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            yield None, b"", "unverified"
            return
        with ExitStack() as keeper:
            keeper.callback(self.close, h)
            actual = c.create_unicode_buffer(1024)
            length = w.DWORD(len(actual))
            known = c.create_unicode_buffer(260)
            info = (w.FILETIME * 4)()
            if (not self.path(h, 0, actual, c.byref(length)) or
                    self.program_files(None, 0x26, None, 0, known) or not known.value or
                    not self.times(h, *(c.byref(info[i]) for i in range(4))) or not self._alive(h)):
                yield None, b"", "unverified"
                return
            parent = Path(known.value) / "Core Temp"
            expected = parent / APP
            if str(expected).casefold() != actual.value.casefold():
                yield None, b"", "unverified"
                return
            _open(parent.parent, keeper, directory=True, protected=True)
            _open(parent, keeper, directory=True, protected=True)
            image = _open(expected, keeper, protected=True)
            f = expected.stat()
            identity = (pid, info[0].dwHighDateTime, info[0].dwLowDateTime,
                        f.st_dev, f.st_ino, f.st_size, f.st_mtime_ns)
            if self.digest_key != identity:
                if self._digest(image) != REVIEWED_SHA256:
                    yield None, b"", "unverified"
                    return
                self.digest_key = identity
            mapped = self.open_map(4, False, MAPPING)  # FILE_MAP_READ; never Create or Global
            if not mapped:
                yield None, b"", "offline"
                return
            keeper.callback(self.close, mapped)
            view = self.view(mapped, 4, 0, 0, SIZE)
            if not view:
                yield None, b"", "invalid"
                return
            keeper.callback(self.unmap, view)
            data = c.string_at(view, SIZE)
            if not self._alive(h):
                yield None, b"", "offline"
                return
            yield identity, data, "candidate"


def exclusive_for_hub(*, include_hub=True):
    """Fresh guard for every Hub consent request; unknown is denied, never killed."""
    try:
        core, competing = WindowsCoreTemp().peers(include_hub=include_hub)
        return not core and not competing
    except (OSError, ValueError, AttributeError, TypeError, RuntimeError):
        return False
