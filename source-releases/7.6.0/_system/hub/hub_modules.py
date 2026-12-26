"""Declarative module registry for Rebuilt. Existing first-party code stays owned by Hub.
Nothing here imports extension code, accesses credentials, or performs network I/O.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time

MAX_MANIFEST = 32 * 1024
MAX_STATE = 2 * 1024 * 1024
MAX_MODULES = 48
ID = re.compile(r"local\.[a-z][a-z0-9-]{0,39}\Z")
FIELD = re.compile(r"[a-z][a-z0-9-]{0,39}\Z")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
BUILTINS = {
    "hub.temperatures": {
        "title": {"uk": "Температури", "en": "Temperatures"},
        "description": {"uk": "Наявні показники CPU/GPU, панелі та налаштування.", "en": "Existing CPU/GPU readings, panels and settings."},
        "routes": ["/desktop/thermal", "/desktop/thermal/settings"],
        "permissions": ["native.sensors"],
        "icon": "activity",
    },
    "hub.telegram": {
        "title": {"uk": "Чат-бот Telegram", "en": "Telegram chatbot"},
        "description": {"uk": "Наявні панелі огляду, модерації та налаштувань.", "en": "Existing overview, moderation and settings panels."},
        "routes": ["/telegram"],
        "permissions": ["native.telegram"],
        "icon": "send",
    },
    "hub.mistralember": {
        "title": {"uk": "MistralEmber", "en": "MistralEmber"},
        "description": {"uk": "Наявна інтеграція MistralEmber з її моделями та налаштуваннями.", "en": "Existing MistralEmber integration, models and settings."},
        "routes": ["/mistralember"],
        "permissions": ["native.ember"],
        "icon": "flame",
    },
    "hub.skyline": {
        "title": {"uk": "Skyline", "en": "Skyline"},
        "description": {"uk": "Наявні інструменти керування, браузера і пам’яті.", "en": "Existing control, browser and memory tools."},
        "routes": ["/sky", "/control", "/memory"],
        "permissions": ["native.skyline"],
        "icon": "orbit",
    },
    "hub.model-similarity": {
        "title": {"uk": "Тест схожості моделі", "en": "Model similarity test"},
        "description": {"uk": "Наявний тест у нижній частині сторінки «Моделі».", "en": "Existing test at the end of the Models page."},
        "routes": ["/models/dubias"],
        "permissions": ["native.model-similarity"],
        "icon": "sparkles",
    },
}



# Informational, compiled allowlist. These descriptors do not import or move
# code and are never accepted from a local/downloaded module. The native
# host remains responsible for dependency ordering and resource cleanup.
BUILTIN_BINDINGS = {
    "hub.temperatures": {
        "adapter": "desktop_apps.DesktopPortal",
        "entrypoints": ["desktop_apps.DesktopPortal", "DesktopPage", "ThermalSettings"],
        "sourcePaths": ["_system/hub/desktop_apps", "_system/hub/sensors",
                        "_system/ui/js/desktop-nav.js", "_system/ui/js/thermal-settings.js",
                        "_system/ui/desktop.css", "_system/ui/thermal.css"],
        "sharedHost": "ember.host.Portal",
    },
    "hub.telegram": {
        "adapter": "telegram_mod.Portal",
        "entrypoints": ["telegram_mod.Portal", "TelegramPage"],
        "sourcePaths": ["_system/hub/telegram_mod", "_system/ui/js/telegram-nav.js"],
        "sharedHost": "ember.host.Portal",
    },
    "hub.mistralember": {
        "adapter": "ember.host.Portal",
        "entrypoints": ["ember.host.Portal", "EmberPage"],
        "sourcePaths": ["_system/hub/ember", "_system/ui/js/ember-nav.js", "_system/ui/ember.css"],
        "sharedHost": "ember.host.Portal",
    },
    "hub.skyline": {
        "adapter": "compass.Portal",
        "entrypoints": ["compass.Portal", "CompassPage"],
        "sourcePaths": ["_system/hub/compass", "_system/ui/js/compass-nav.js"],
        "sharedHost": "ember.host.Portal",
    },
    "hub.model-similarity": {
        "adapter": "hub_runtime.services.dubias_online",
        "entrypoints": ["hub_runtime.services.dubias_online.create_round",
                        "hub_runtime.services.dubias_online.verify", "BenchmarkCard"],
        "sourcePaths": ["_system/hub/hub_runtime/services/dubias_online.py",
                        "_system/ui/js/benchmark.js", "_system/ui/js/dubias-appearance.js",
                        "_system/ui/dubias.css", "_system/ui/js/pages/models.js"],
        "sharedHost": None,
    },
}
for _mid, _binding in BUILTIN_BINDINGS.items():
    BUILTINS[_mid]["binding"] = _binding


class ModuleError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(value, message="Invalid module declaration", status=400):
    if not value:
        raise ModuleError(message, status)


def _object_pairs(items):
    result = {}
    for key, val in items:
        require(key not in result, "Duplicate JSON member")
        result[key] = val
    return result


def _load_json(data, maximum):
    require(isinstance(data, bytes) and 0 < len(data) <= maximum, "Invalid module file size")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_object_pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ModuleError("Non-finite JSON value")))
    except ModuleError:
        raise
    except (ValueError, RecursionError):
        # Includes JSONDecodeError, UTF-8 decode failures and Python's bounded
        # integer conversion. A bad authored file must not take down the catalogue.
        raise ModuleError("Invalid module JSON") from None


def _encode(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


def _text(value, limit):
    require(isinstance(value, str) and 0 < len(value.strip()) <= len(value) <= limit
            and not any((ord(ch) < 32 and ch != "\n") or 0xD800 <= ord(ch) <= 0xDFFF for ch in value),
            "Invalid localized text")
    return value


def _locale(value, limit):
    require(isinstance(value, dict) and set(value) == {"uk", "en"}, "Both uk and en are required")
    for part in value.values():
        _text(part, limit)
    return value


def _semver(value):
    require(isinstance(value, str) and VERSION.fullmatch(value), "Use numeric X.Y.Z version")
    return tuple(map(int, value.split(".")))


def _field_id(value):
    require(isinstance(value, str) and FIELD.fullmatch(value), "Invalid field id")
    return value


def _validate_manifest(obj, expected_id=None):
    require(isinstance(obj, dict) and set(obj) <= {"id", "version", "apiVersion", "title",
            "description", "permissions", "panel", "home"}
            and {"id", "version", "apiVersion", "title", "description", "permissions", "panel"} <= set(obj))
    mid = obj["id"]
    require(isinstance(mid, str) and ID.fullmatch(mid) and (expected_id is None or mid == expected_id),
            "Invalid local module id")
    _semver(obj["version"])
    require(type(obj["apiVersion"]) is int and obj["apiVersion"] == 1, "Unsupported Module API")
    _locale(obj["title"], 96)
    _locale(obj["description"], 420)
    require(obj["permissions"] in ([], ["module.storage"]), "Unsupported permission")
    if "home" in obj:
        require(type(obj["home"]) is bool, "Home is a boolean")
    panel = obj["panel"]
    require(isinstance(panel, dict) and set(panel) == {"fields"} and isinstance(panel["fields"], list)
            and 1 <= len(panel["fields"]) <= 12, "Invalid panel fields")
    ids = set()
    writable = False
    for field in panel["fields"]:
        require(isinstance(field, dict))
        fid = _field_id(field.get("id"))
        require(fid not in ids, "Duplicate field id")
        ids.add(fid)
        _locale(field.get("label"), 96)
        kind = field.get("kind")
        common = {"id", "kind", "label"}
        if kind == "note":
            require(set(field) == common | {"text"})
            _locale(field["text"], 800)
        elif kind == "toggle":
            require(set(field) == common | {"default"} and type(field["default"]) is bool)
            writable = True
        elif kind == "choice":
            require(set(field) == common | {"default", "options"})
            options = field["options"]
            require(isinstance(options, list) and 2 <= len(options) <= 6)
            opts = set()
            for opt in options:
                require(isinstance(opt, dict) and set(opt) == {"id", "label"})
                oid = _field_id(opt["id"])
                require(oid not in opts)
                opts.add(oid)
                _locale(opt["label"], 96)
            require(isinstance(field["default"], str) and field["default"] in opts)
            writable = True
        else:
            raise ModuleError("Unsupported module field")
    require(not writable or obj["permissions"] == ["module.storage"], "Writable fields need module.storage")
    return copy.deepcopy(obj)


def validate_local_manifest(raw, expected_id=None):
    """Strict JSON validation; no side effects. The exact input bytes are hash-pinned."""
    return _validate_manifest(_load_json(raw, MAX_MANIFEST), expected_id)


def _ordinary(path, directory):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024,
            "Module path cannot be a link or junction")
    require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
            "Invalid module path type")


def _absolute(path):
    return Path(os.path.abspath(path))


def _checked(path, directory=False, create=False):
    path = _absolute(path)
    parts = (*reversed(path.parents), path) if directory else tuple(reversed(path.parents))
    for item in parts:
        if not os.path.lexists(item):
            if not create:
                return path
            try:
                item.mkdir()
            except FileExistsError:
                pass
        _ordinary(item, True)
    if not directory and os.path.lexists(path):
        _ordinary(path, False)
    return path


def _read(path, maximum):
    path = _checked(path)
    require(os.path.lexists(path), "Module file is missing", 404)
    _ordinary(path, False)
    # Use ordinary open and a second type check. No user-selected or absolute paths in protocol.
    with path.open("rb") as stream:
        result = stream.read(maximum + 1)
    _ordinary(path, False)
    require(0 < len(result) <= maximum, "Module file exceeds size limit")
    return result


def is_public_install(install_root):
    """Read only a fixed, host-owned package marker. Absent is legacy; malformed
    or linked markers fail closed. A module manifest cannot opt into this mode.
    """
    base = _checked(_absolute(install_root), directory=True)
    require(base.is_dir(), "Hub installation root missing")
    marker = _checked(base / "_system" / "public-install.json")
    if not os.path.lexists(marker):
        return False
    obj = _load_json(_read(marker, 1024), 1024)
    require(isinstance(obj, dict) and set(obj) == {"schema", "mode"}
            and type(obj["schema"]) is int and obj["schema"] == 1
            and obj["mode"] == "public", "Invalid public installation marker")
    return True


def _record(raw, source, expected_id):
    manifest = validate_local_manifest(raw, expected_id)
    return {"manifest": manifest, "manifestHash": hashlib.sha256(raw).hexdigest(), "source": source}


def _restore_record(record, mid):
    require(isinstance(record, dict) and set(record) == {"manifest", "manifestHash", "source"}
            and record["source"] in ("local", "github")
            and isinstance(record["manifestHash"], str) and DIGEST.fullmatch(record["manifestHash"]),
            "Invalid installed module record")
    _validate_manifest(record["manifest"], mid)
    return copy.deepcopy(record)


def _value_ok(field, val):
    if field["kind"] == "toggle":
        return type(val) is bool
    if field["kind"] == "choice":
        return isinstance(val, str) and val in {opt["id"] for opt in field["options"]}
    return False


def _settings(manifest, prior):
    prior = prior if isinstance(prior, dict) else {}
    return {field["id"]: prior[field["id"]] if field["id"] in prior and _value_ok(field, prior[field["id"]])
            else field["default"] for field in manifest["panel"]["fields"] if field["kind"] != "note"}


def _state_io(fun, *args):
    """Windows normal file handles can briefly deny open/rename during replacement.
    Retry only state reads/renames; never relax ACL, change flags or remove files.
    Persistent permission errors propagate unchanged within ~100 ms.
    """
    if os.name != "nt":
        return fun(*args)
    for delay in (.002, .004, .008, .016, .032, .04, None):
        try:
            return fun(*args)
        except PermissionError as exc:
            code = getattr(exc, "winerror", None)
            # CRT rb opens can expose only EACCES, with no winerror.
            if delay is None or not (code in (5, 32, 33) or (code is None and exc.errno == errno.EACCES)):
                raise
            time.sleep(delay)


@contextmanager
def _profile_writer(state_dir):
    """Coordinate a single atomic commit from cooperating Hub processes.
    The zero-length, non-secret marker is retained to keep one stable inode.
    The OS releases its lock even when a writer exits unexpectedly.
    """
    _checked(state_dir, directory=True, create=True)
    path = _checked(state_dir / ".modules-writer.lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        _ordinary(path, False)
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                os.path.samestat(info, path.lstat()), "Invalid module writer lock")
        if os.name == "nt":
            import msvcrt
            # Windows supports locking a byte range beyond EOF.
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK) and getattr(exc, "winerror", None) not in (32, 33):
                    raise
                raise ModuleError("Module state is busy; refresh first", 409) from None
            try:
                yield
            finally:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ModuleError("Module state is busy; refresh first", 409) from None
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


_GUARD = threading.RLock()
_PET_ID = "hub.pet"


class ModuleRegistry:
    """Installation root is trusted; state_dir is a host-chosen, isolated profile directory.
    No remote requests. Catalog provider returns already validated, cached metadata only.
    """
    def __init__(self, root, *, state_dir=None, catalog_provider=None, install_root=None,
                 private_root=None, catalog_root=None, pet_installed_root=None, pet_source_root=None):
        self.root = _absolute(root)
        _checked(self.root, directory=True)
        require(self.root.is_dir(), "Hub module workspace missing")
        # Only host-selected installation code can supply trusted builtins.
        # Local/catalog module paths still resolve beneath the user workspace.
        self.install_root = _absolute(install_root if install_root is not None else self.root)
        self.public_install = is_public_install(self.install_root)
        self.state_dir = _absolute(state_dir if state_dir is not None else self.root / "Modules")
        self.catalog_root = self.root / "Modules" / "catalog"
        if private_root is not None or catalog_root is not None:
            require(self.public_install and private_root is not None and
                    catalog_root is not None and state_dir is not None,
                    "Separate module storage requires a public install")
            private = _checked(_absolute(private_root), directory=True)
            self.catalog_root = _checked(_absolute(catalog_root), directory=True)
            _checked(self.state_dir, directory=True)
            require(private.is_dir() and not any(
                private.is_relative_to(p) or p.is_relative_to(private)
                for p in (self.root, self.install_root)) and
                all(p != private and p.is_relative_to(private)
                    for p in (self.catalog_root, self.state_dir)) and
                not (self.catalog_root.is_relative_to(self.state_dir) or
                     self.state_dir.is_relative_to(self.catalog_root)),
                "Invalid separate module storage roots")
        self.state_path = self.state_dir / ".modules-state.json"
        self.catalog_provider = catalog_provider
        self._pet = None
        # Only the host selects the local artifact source and profile-isolated
        # installed root; neither can be chosen through module action fields.
        require(pet_source_root is None or pet_installed_root is not None,
                "Pet installed root required")
        if self.public_install and pet_installed_root is not None:
            from pet_package import PetPackageInstaller
            pet_root = _absolute(pet_installed_root)
            installed_parent = _absolute(self.root / "Modules" / "installed")
            require(pet_root.is_relative_to(installed_parent),
                    "Pet installed root must stay in the selected user Modules/installed directory")
            self._pet = PetPackageInstaller(pet_root, source_root=pet_source_root)
        self._builtin = {}
        for mid, expected in BUILTINS.items():
            path = _checked(self.install_root / "_system" / "modules" / "builtin" / mid / "module.json")
            # Public packages may carry zero builtins. A present but unsafe or
            # malformed manifest is still an error, not an optional absence.
            if self.public_install and not os.path.lexists(path):
                continue
            raw = _read(path, MAX_MANIFEST)
            obj = _load_json(raw, MAX_MANIFEST)
            require(isinstance(obj, dict) and set(obj) == {"id", "apiVersion", "version", *expected},
                    "Invalid trusted builtin manifest")
            require(obj["id"] == mid and type(obj["apiVersion"]) is int and obj["apiVersion"] == 1
                    and all(obj[key] == value for key, value in expected.items()), "Builtin manifest mismatch")
            _semver(obj["version"])
            self._builtin[mid] = {"manifest": obj, "manifestHash": hashlib.sha256(raw).hexdigest(), "source": "builtin"}

    def _builtin_default(self):
        enabled = not self.public_install
        return {"installed": enabled, "enabled": enabled}

    def _initial(self):
        return {"schema": 1, "revision": 0,
                "builtin": {mid: self._builtin_default()
                            for mid in (*self._builtin, *([_PET_ID] if self._pet is not None else []))},
                "local": {}}

    def _load(self):
        def read_current():
            path = _checked(self.state_path)
            try:
                _ordinary(path, False)
            except FileNotFoundError:
                return None
            return _read(path, MAX_STATE)
        raw = _state_io(read_current)
        if raw is None:
            return self._initial()
        obj = _load_json(raw, MAX_STATE)
        require(isinstance(obj, dict) and set(obj) == {"schema", "revision", "builtin", "local"}
                and type(obj["schema"]) is int and obj["schema"] == 1
                and type(obj["revision"]) is int and 0 <= obj["revision"] < 2**53
                and isinstance(obj["builtin"], dict)
                and set(obj["builtin"]) <= (set(BUILTINS) | ({_PET_ID} if self.public_install else set()))
                and isinstance(obj["local"], dict) and len(obj["local"]) <= MAX_MODULES,
                "Invalid module state")
        for mid in self._builtin:
            obj["builtin"].setdefault(mid, self._builtin_default())
        if self._pet is not None:
            obj["builtin"].setdefault(_PET_ID, self._builtin_default())
        # A public upgrade can omit a formerly present trusted manifest.
        # Preserve validated old selection records (without activating them);
        # do not discard user state or allow a new/unknown trusted ID.
        for mid, entry in obj["builtin"].items():
            require(isinstance(entry, dict) and set(entry) == {"installed", "enabled"}
                    and type(entry["installed"]) is bool and type(entry["enabled"]) is bool
                    and (entry["installed"] or not entry["enabled"]), "Invalid trusted module state")
        for mid, entry in obj["local"].items():
            require(isinstance(mid, str) and ID.fullmatch(mid)
                    and isinstance(entry, dict) and set(entry) == {"installed", "enabled", "current", "previous", "settings"}
                    and type(entry["installed"]) is bool and type(entry["enabled"]) is bool
                    and (entry["installed"] or not entry["enabled"]), "Invalid local module state")
            current = _restore_record(entry["current"], mid)
            if entry["previous"] is not None:
                _restore_record(entry["previous"], mid)
            fields = {f["id"]: f for f in current["manifest"]["panel"]["fields"] if f["kind"] != "note"}
            vals = entry["settings"]
            require(isinstance(vals, dict) and vals.keys() == fields.keys()
                    and all(_value_ok(f, vals[fid]) for fid, f in fields.items()),
                    "Invalid installed module settings")
        return obj

    def _write(self, state):
        raw = _encode(state)
        require(len(raw) <= MAX_STATE, "Module state quota reached")
        _checked(self.state_dir, directory=True, create=True)
        target = _checked(self.state_path)
        tmp = target.with_name(".modules-state-" + secrets.token_hex(12) + ".tmp")
        try:
            with tmp.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            _checked(target)
            _state_io(os.replace, tmp, target)
        finally:
            if os.path.lexists(tmp):
                _ordinary(tmp, False)
                tmp.unlink()

    def _candidates(self):
        candidates = {}
        rejected = []
        unavailable = []
        try:
            local = _checked(self.root / "Modules" / "local", directory=True)
            children = sorted(local.iterdir(), key=lambda path: path.name) if os.path.lexists(local) else []
        except (ModuleError, OSError):
            # Ignore only the optional authored source, never damaged profile
            # state. Do not follow rejected paths or report personal path names.
            children = []
            unavailable.append("local")
        for child in children:
            mid = child.name
            if not ID.fullmatch(mid):
                continue
            if len(candidates) >= MAX_MODULES:
                break
            try:
                _ordinary(child, True)
                raw = _read(child / "module.json", MAX_MANIFEST)
                item = _record(raw, "local", mid)
                candidates.setdefault(mid, {})[item["manifest"]["version"]] = item
            except (OSError, ModuleError):
                rejected.append(mid)
        rows = self.catalog_provider() if self.catalog_provider else []
        require(isinstance(rows, (list, tuple)) and len(rows) <= MAX_MODULES * 8, "Invalid cached catalog")
        conflicts = set()
        for row in rows:
            mid = row.get("id") if isinstance(row, dict) else None
            try:
                require(isinstance(mid, str) and ID.fullmatch(mid))
                if mid not in candidates and len(candidates) >= MAX_MODULES:
                    # The quota bounds distinct IDs, not later versions of an
                    # already visible module. Continue reading those cache rows.
                    continue
                ver = row.get("version")
                _semver(ver)
                digest = row.get("sha256")
                require(isinstance(digest, str) and DIGEST.fullmatch(digest))
                expected = self.catalog_root / mid / ver / "module.json"
                require(isinstance(row.get("path"), (str, os.PathLike)) and _absolute(row["path"]) == expected)
                raw = _read(expected, MAX_MANIFEST)
                require(hashlib.sha256(raw).hexdigest() == digest, "Cached module hash mismatch")
                item = _record(raw, "github", mid)
                require(item["manifest"]["version"] == ver, "Cached module version mismatch")
                versions = candidates.setdefault(mid, {})
                if ver in versions and versions[ver]["manifestHash"] != item["manifestHash"]:
                    conflicts.add((mid, ver))
                    continue
                versions.setdefault(ver, item)
            except (OSError, ModuleError):
                if isinstance(mid, str) and ID.fullmatch(mid):
                    rejected.append(mid)
        for mid, version in conflicts:
            candidates[mid].pop(version, None)
            rejected.append(mid)
        return candidates, sorted(set(rejected))[:MAX_MODULES], unavailable

    @staticmethod
    def _versions(records):
        return [{"version": ver, "manifestHash": record["manifestHash"], "source": record["source"]}
                for ver, record in sorted(records.items(), key=lambda item: _semver(item[0]), reverse=True)]

    def _row(self, mid, record, installed, enabled, actions, versions, settings, previous=None,
             available=None, update=False):
        manifest = record["manifest"]
        row = {**copy.deepcopy(manifest), "source": record["source"],
               "manifestHash": record["manifestHash"], "installed": installed, "enabled": enabled,
               "installedVersion": manifest["version"] if installed else None,
               "availableVersion": available, "previousVersion": previous, "availableVersions": [v["version"] for v in versions],
               "versions": versions, "updateAvailable": update, "actions": actions, "settings": copy.deepcopy(settings)}
        if record["source"] != "builtin":
            row["routes"] = ["/module/" + mid]
            row["icon"] = "box"
        return row

    def _snapshot(self, state, candidates, rejected, unavailable):
        rows = []
        for mid, record in self._builtin.items():
            entry = state["builtin"][mid]
            actions = ["disable", "uninstall"] if entry["enabled"] else (["enable", "uninstall"] if entry["installed"] else ["install"])
            ver = record["manifest"]["version"]
            rows.append(self._row(mid, record, entry["installed"], entry["enabled"], actions,
                                  self._versions({ver: record}), {}, available=ver))
        if self._pet is not None:
            from pet_package import PET_RECORD
            previous = state["builtin"][_PET_ID]
            status = self._pet.status()
            physical, source = status["installed"], status["source"]
            if physical != "absent" or source != "absent" or previous["installed"]:
                installed = previous["installed"] and physical == "valid"
                enabled = installed and previous["enabled"]
                actions = []
                if previous["enabled"]:
                    actions.append("disable")
                if installed:
                    if not enabled: actions.append("enable")
                    actions.append("uninstall")
                elif physical != "damaged":
                    if previous["installed"]: actions.append("uninstall")
                    if source == "valid" or physical == "valid": actions.append("install")
                ver = PET_RECORD["manifest"]["version"]
                available = ver if source == "valid" or physical == "valid" else None
                row = self._row(_PET_ID, PET_RECORD, installed, enabled, actions,
                                self._versions({ver: PET_RECORD}) if available else [], {}, available=available)
                row.update(artifactState=physical, artifactSourceState=source)
                rows.append(row)
        for mid in sorted(set(candidates) | set(state["local"])):
            entry = state["local"].get(mid)
            present = candidates.get(mid, {})
            options = dict(present)
            # Installed and rollback manifests are immutable approved snapshots. A different
            # authored file with the same version never silently changes those snapshots.
            if entry:
                for rec in (entry["current"], entry["previous"]):
                    if rec is not None:
                        ver = rec["manifest"]["version"]
                        if ver in options and options[ver]["manifestHash"] != rec["manifestHash"]:
                            if mid not in rejected:
                                rejected.append(mid)
                        options[ver] = rec
            if not options:
                continue
            versions = self._versions(options)
            latest = versions[0]["version"]
            record = entry["current"] if entry and entry["installed"] else options[latest]
            installed = bool(entry and entry["installed"])
            enabled = bool(installed and entry["enabled"])
            old = entry["previous"]["manifest"]["version"] if entry and entry["previous"] else None
            update = installed and _semver(latest) > _semver(record["manifest"]["version"])
            actions = ["disable", "uninstall"] if enabled else (["enable", "uninstall"] if installed else ["install"])
            if update:
                actions.append("update")
            if installed and old is not None and _semver(old) < _semver(record["manifest"]["version"]):
                actions.append("rollback")
            if enabled and "module.storage" in record["manifest"]["permissions"]:
                actions.append("setting")
            values = _settings(record["manifest"], entry["settings"] if entry else {})
            rows.append(self._row(mid, record, installed, enabled, actions, versions, values, old, latest, update))
        view = {"revision": state["revision"], "modules": rows, "rejected": sorted(set(rejected))[:MAX_MODULES],
                "installMode": "public" if self.public_install else "legacy"}
        if unavailable:
            view["unavailableSources"] = list(unavailable)
        return view

    def snapshot(self):
        with _GUARD:
            state = self._load()
            candidates, rejected, unavailable = self._candidates()
            return self._snapshot(state, candidates, rejected, unavailable)

    def enabled(self, module_id):
        if not isinstance(module_id, str):
            return False
        with _GUARD:
            state = self._load()
            if module_id == _PET_ID:
                entry = state["builtin"].get(_PET_ID)
                return bool(self._pet is not None and entry and entry["installed"] and entry["enabled"]
                            and self._pet.installed_valid())
            if module_id in BUILTINS:
                # An omitted trusted package is never enabled, even when a
                # prior installation left a validated preference record.
                return bool(module_id in self._builtin and state["builtin"][module_id]["enabled"])
            entry = state["local"].get(module_id)
            return bool(entry and entry["installed"] and entry["enabled"])

    def pet_selection_supported(self):
        return self.public_install and self._pet is not None

    def select_pet_source(self, root):
        """Host-only: called after the native owner folder picker, never HTTP path data."""
        with _GUARD:
            require(self.pet_selection_supported(), "Pet packages unavailable", 409)
            from pet_package import PetPackageInstaller
            selected = PetPackageInstaller(self._pet.installed_root, source_root=root)
            require(selected.status()["source"] == "valid", "Selected pet package did not match release pins",409)
            self._pet = selected

    def pet_asset(self, name, *, revision=None):
        """Exact pinned bytes, bound to the current local approval revision."""
        with _GUARD:
            state = self._load()
            if revision is not None:
                require(type(revision) is int and state["revision"] == revision,
                        "Pet asset authorization expired",403)
            entry = state["builtin"].get(_PET_ID)
            require(self._pet is not None and entry and entry["installed"] and entry["enabled"],
                    "Pet module unavailable",404)
            return self._pet.read_asset(name)

    def act(self, body):
        require(isinstance(body, dict) and set(body) <= {"op", "id", "revision", "targetVersion",
                "manifestHash", "field", "value"}, "Unknown module action member")
        op, mid, rev = body.get("op"), body.get("id"), body.get("revision")
        require(isinstance(op, str) and isinstance(mid, str) and type(rev) is int,
                "Module action, id and revision are required")
        with _GUARD:
            state = self._load()
            require(rev == state["revision"], "Module state changed; refresh first", 409)
            candidates, rejected, unavailable = self._candidates()
            snapshot = self._snapshot(state, candidates, rejected, unavailable)
            match = next((row for row in snapshot["modules"] if row["id"] == mid), None)
            require(match is not None, "Module not found", 404)
            require(op in match["actions"], "Action is not available for this module", 409)
            next_state = copy.deepcopy(state)
            if mid == _PET_ID:
                require(self._pet is not None and set(body) == {"op", "id", "revision"},
                        "Unexpected first-party package action fields")
                entry = next_state["builtin"][_PET_ID]
                # One exact compiled immutable version, approved by local revision-bound action.
                if op == "install": entry.update(installed=True, enabled=True)
                elif op == "enable": entry["enabled"] = True
                elif op == "disable": entry["enabled"] = False
                elif op == "uninstall": entry.update(installed=False, enabled=False)
            elif mid in self._builtin:
                require(set(body) == {"op", "id", "revision"}, "Unexpected builtin action fields")
                entry = next_state["builtin"][mid]
                if op == "install":
                    entry.update(installed=True, enabled=True)
                elif op == "enable":
                    entry["enabled"] = True
                elif op == "disable":
                    entry["enabled"] = False
                elif op == "uninstall":
                    entry.update(installed=False, enabled=False)
            else:
                entry = next_state["local"].get(mid)
                options = dict(candidates.get(mid, {}))
                if entry:
                    for rec in (entry["current"], entry["previous"]):
                        if rec is not None:
                            options[rec["manifest"]["version"]] = rec
                if op in ("disable", "uninstall"):
                    require(set(body) == {"op", "id", "revision"})
                    entry["enabled"] = False
                    if op == "uninstall":
                        entry["installed"] = False
                elif op in ("install", "update", "rollback"):
                    require(set(body) == {"op", "id", "revision", "targetVersion", "manifestHash"},
                            "Exact version and manifest approval are required")
                    target = body["targetVersion"]
                    _semver(target)
                    record = options.get(target)
                    require(record is not None and body["manifestHash"] == record["manifestHash"],
                            "Manifest changed; review and approve again", 409)
                    if op == "update":
                        require(_semver(target) > _semver(entry["current"]["manifest"]["version"]),
                                "Update must move to a newer version", 409)
                    if op == "rollback":
                        require(entry["previous"] is not None and record == entry["previous"],
                                "Rollback only to previously installed version", 409)
                    old = entry["current"] if entry is not None else None
                    previous = old if old is not None and old != record else (entry["previous"] if entry else None)
                    values = _settings(record["manifest"], entry["settings"] if entry else {})
                    next_state["local"][mid] = {"installed": True, "enabled": entry["enabled"] if op != "install" else True,
                                              "current": copy.deepcopy(record), "previous": copy.deepcopy(previous), "settings": values}
                elif op == "enable":
                    require(set(body) == {"op", "id", "revision", "manifestHash"})
                    require(body["manifestHash"] == entry["current"]["manifestHash"],
                            "Manifest changed; review and approve again", 409)
                    entry["enabled"] = True
                elif op == "setting":
                    require(set(body) == {"op", "id", "revision", "manifestHash", "field", "value"})
                    require(body["manifestHash"] == entry["current"]["manifestHash"],
                            "Manifest changed; review and approve again", 409)
                    field = next((field for field in entry["current"]["manifest"]["panel"]["fields"]
                                  if field["id"] == body["field"]), None)
                    require(field is not None and _value_ok(field, body["value"]), "Invalid module setting")
                    entry["settings"][field["id"]] = body["value"]
            require(len(next_state["local"]) <= MAX_MODULES, "Module limit reached")
            next_state["revision"] += 1
            require(next_state["revision"] < 2**53, "Module revision limit reached", 409)
            # _GUARD already serializes threads. Another Hub process using this
            # profile must not commit an operation prepared from the same revision.
            with _profile_writer(self.state_dir):
                require(state == self._load(), "Module state changed; refresh first", 409)
                if mid == _PET_ID:
                    with self._pet.transition(op):
                        self._write(next_state)
                else:
                    self._write(next_state)
            return self._snapshot(next_state, candidates, rejected, unavailable)
