"""Per-user Windows data locations for AI Sync Hub (standalone candidate).

Import is inert. Only Windows Known Folder APIs discover production roots.
No migration, auth discovery, registry modification, or account use.
"""
from __future__ import annotations

import ctypes
import hashlib
from ctypes import wintypes
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import tempfile
from uuid import UUID


FOLDER_IDS = {
    "desktop": UUID("B4BFCC3A-DB2C-424C-B029-7FE99A87C641"),
    "local_app_data": UUID("F1B32785-6FBA-4FCF-9D55-7B8E7F157091"),
}
PROFILE_ID = re.compile(r"[\w-][\w.-]{0,63}", re.UNICODE)
PRODUCT = "AI Sync Hub"
PUBLIC_FOLDER = "AI Sync Hub Data"
PUBLIC_MARKER = "_system/public-install.json"
PUBLIC_MARKER_CONTENT = '{"schema":1,"mode":"public"}'
LOCAL_MODULE_GUIDE = "_system/hub/local-module-AGENTS.md"
LOCAL_MODULE_GUIDE_SHA256 = "d4dd7df595a96d9f78675da081d876cd7b682ecf92bcf096d9c392d46ff4f3c1"
LOCAL_MODULE_GUIDE_MAX = 8192


def is_public_install(install_dir) -> bool:
    """Use the registry's public-package identity parser without legacy fallback.

    A missing canonical marker under an existing ordinary install root is
    the only legacy case. Probe ancestors and marker with lstat first so
    access errors are not mistaken for absence by os.path.lexists.
    """
    root = _absolute(install_dir)
    try:
        _ordinary(root, must_exist=True)
        _ordinary(root / "_system")
        marker = root / PUBLIC_MARKER
        try:
            marker.lstat()
        except FileNotFoundError:
            present = False
        else:
            present = True
        # Module registry is inert at import and does not import this helper.
        # It owns the schema, bounded read, ordinary-file and link checks.
        from hub_modules import is_public_install as registry_identity
        public = registry_identity(root)
        if public is not present:
            raise DataPathError("Public install marker changed during validation")
        return public
    except Exception as exc:
        raise DataPathError("Hub installation identity is invalid or unavailable") from exc


class DataPathError(ValueError):
    pass


class _GUID(ctypes.Structure):
    _fields_ = (
        ("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8),
    )


def windows_known_folder(name: str) -> Path:
    """Get the current Windows user's existing known folder; never guess it."""
    if os.name != "nt" or name not in FOLDER_IDS:
        raise DataPathError("Unsupported known folder")
    guid = _GUID.from_buffer_copy(FOLDER_IDS[name].bytes_le)
    shell = ctypes.WinDLL("shell32")
    ole = ctypes.WinDLL("ole32")
    get = shell.SHGetKnownFolderPath
    get.argtypes = (ctypes.POINTER(_GUID), wintypes.DWORD, wintypes.HANDLE,
                    ctypes.POINTER(ctypes.c_void_p))
    get.restype = ctypes.c_long
    free = ole.CoTaskMemFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = None
    result = ctypes.c_void_p()
    try:
        # Default flags: no creation, no alternate environment-variable fallback.
        hr = get(ctypes.byref(guid), 0, None, ctypes.byref(result))
        if hr != 0 or not result.value:
            raise DataPathError("Windows known folder is not available")
        value = ctypes.wstring_at(result.value)
        if not value:
            raise DataPathError("Windows known folder is empty")
        return Path(value)
    finally:
        if result.value:
            free(result)


def _absolute(value) -> Path:
    p = Path(value)
    if not p.is_absolute() or ".." in p.parts:
        raise DataPathError("Data root must be an absolute, normalized path")
    # This contract supports local disks, not network/extended device paths.
    if os.name == "nt" and not re.fullmatch(r"[A-Za-z]:", p.drive):
        raise DataPathError("Use a known folder on a local drive")
    if os.name == "nt" and any(":" in part or part.endswith((".", " "))
                               for part in p.parts[1:]):
        raise DataPathError("Unsupported folder path")
    return p


def _ordinary(p: Path, *, must_exist: bool = False) -> None:
    # Inspect existing ancestors without following symlinks or junctions.
    for item in reversed((p, *p.parents)):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if must_exist:
                raise DataPathError("Known folder does not exist") from None
            continue
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise DataPathError("Data path is not an ordinary directory")
        if os.name == "nt" and item == Path(item.anchor):
            get_type = ctypes.WinDLL("kernel32").GetDriveTypeW
            get_type.argtypes = (ctypes.c_wchar_p,)
            get_type.restype = wintypes.UINT
            if get_type(item.anchor) != 3:  # DRIVE_FIXED
                raise DataPathError("Use a known folder on a fixed local drive")


def _ordinary_guide_file(info):
    return (stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & 0x400)


def _seed_local_module_guide(loc):
    """Best effort, public installs only. No replacement or migration.

    Verify the bundled bytes before creating anything. The final publication
    is exclusive (Windows rename fails if destination exists; POSIX link is
    likewise no-replace), including another instance winning the race.
    Like ensure_layout, this is not a sandbox against the same Windows user
    swapping directory ancestors mid-operation.
    """
    dest = loc.modules_local / "AGENTS.md"
    temp = None
    created = None
    parent = None
    try:
        # Never read, open, resolve, or replace a user's existing guide.
        _ordinary(loc.modules_local, must_exist=True)
        parent = loc.modules_local.lstat()
        try:
            dest.lstat()
            return
        except FileNotFoundError:
            pass
        if not is_public_install(loc.install):
            return
        template = loc.install / LOCAL_MODULE_GUIDE
        _ordinary(template.parent, must_exist=True)
        first = template.lstat()
        if not _ordinary_guide_file(first) or not 0 < first.st_size <= LOCAL_MODULE_GUIDE_MAX:
            return
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(template, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not _ordinary_guide_file(opened) or not os.path.samestat(first, opened):
                return
            raw = stream.read(LOCAL_MODULE_GUIDE_MAX + 1)
        _ordinary(template.parent, must_exist=True)
        final = template.lstat()
        if (not _ordinary_guide_file(final) or not os.path.samestat(first, final)
                or not 0 < len(raw) <= LOCAL_MODULE_GUIDE_MAX
                or hashlib.sha256(raw).hexdigest() != LOCAL_MODULE_GUIDE_SHA256):
            return
        raw.decode("utf-8", errors="strict")
        _ordinary(loc.modules_local, must_exist=True)
        if not os.path.samestat(parent, loc.modules_local.lstat()):
            return
        # mkstemp is exclusive and generated beneath the validated directory.
        fd, name = tempfile.mkstemp(prefix=".hub-guide-", suffix=".tmp",
                                    dir=loc.modules_local)
        temp = Path(name)
        with os.fdopen(fd, "wb") as stream:
            created = os.fstat(stream.fileno())
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        _ordinary(loc.modules_local, must_exist=True)
        if (not os.path.samestat(parent, loc.modules_local.lstat())
                or not os.path.samestat(created, temp.lstat())
                or not _ordinary_guide_file(temp.lstat())):
            return
        if os.name == "nt":
            os.rename(temp, dest)  # Atomic same-directory, no replace on Windows.
        else:
            os.link(temp, dest, follow_symlinks=False)  # Atomic no replace.
    except (OSError, ValueError):
        # A missing/invalid bundled guide or existing destination cannot
        # prevent Hub startup or cause other files to be rewritten.
        pass
    finally:
        if temp is not None and created is not None:
            try:
                _ordinary(loc.modules_local, must_exist=True)
                if (os.path.samestat(parent, loc.modules_local.lstat())
                        and os.path.samestat(created, temp.lstat())):
                    temp.unlink()
            except (OSError, ValueError):
                pass


def _overlap(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


@dataclass(frozen=True)
class UserLocations:
    desktop: Path
    local_app_data: Path
    install: Path

    def __post_init__(self):
        for name in ("desktop", "local_app_data", "install"):
            object.__setattr__(self, name, _absolute(getattr(self, name)))
        _ordinary(self.desktop, must_exist=True)
        _ordinary(self.local_app_data, must_exist=True)
        _ordinary(self.install)
        roots = (self.public, self.private, self.install)
        if any(_overlap(a, b) for i, a in enumerate(roots) for b in roots[i+1:]):
            raise DataPathError("Application and data roots must be separate")
        _ordinary(self.public)
        _ordinary(self.private)

    @classmethod
    def discover(cls, *, install_dir=None, lookup=windows_known_folder):
        desktop = lookup("desktop")
        local = lookup("local_app_data")
        return cls(desktop, local, Path(local) / "Programs" / PRODUCT
                   if install_dir is None else install_dir)

    @property
    def public(self):
        return self.desktop / PUBLIC_FOLDER

    @property
    def private(self):
        return self.local_app_data / PRODUCT

    @property
    def modules(self):
        return self.public / "Modules"

    @property
    def modules_local(self):
        return self.modules / "local"

    @property
    def modules_installed(self):
        return self.modules / "installed"

    @property
    def modules_catalog(self):
        return self.private / "cache" / "module-catalog"

    @property
    def module_state(self):
        return self.private / "state" / "modules"

    @property
    def chats(self):
        return self.public / "Chats"

    def chat_profile(self, profile=""):
        if not isinstance(profile, str) or (profile and (
                not PROFILE_ID.fullmatch(profile) or profile.endswith("."))):
            raise DataPathError("Invalid profile identifier")
        return self.chats if not profile else self.chats / "profiles" / ("profile-" + profile)

    @property
    def settings(self):
        return self.private / "settings"

    @property
    def logs(self):
        return self.private / "logs"

    @property
    def locks(self):
        return self.private / "locks"

    @property
    def runtime(self):
        return self.private / "runtime"

    @property
    def temporary(self):
        return self.private / "temporary"

    @property
    def state(self):
        return self.private / "state"

    def ensure_layout(self):
        """Make user-data directories and seed the optional public local guide.

        No overwrite, deletion of user data, migration or ACL change.
        Refuses a preexisting linked or non-directory descendant, and checks
        the entire layout before creating missing directories. This is not a
        hostile same-account filesystem sandbox.
        """
        paths = (self.public, self.modules, self.modules_local,
                 self.modules_installed, self.chats, self.private,
                 self.settings, self.logs, self.locks, self.runtime, self.state,
                 self.temporary, self.module_state, self.modules_catalog)
        for path in paths:
            _ordinary(path)
        for path in paths:
            _ordinary(path)
            path.mkdir(parents=True, exist_ok=True)
            _ordinary(path, must_exist=True)
        _seed_local_module_guide(self)
        return self
