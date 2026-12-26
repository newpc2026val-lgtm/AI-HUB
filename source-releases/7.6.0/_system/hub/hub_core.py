# -*- coding: utf-8 -*-
"""AI Sync Hub 4.0 — core: configuration, storage, action log, approvals, jobs, system helpers.

Everything here is GUI-agnostic and thread-safe; the API layer and the Qt window both use it.
"""
import base64
import ctypes
import hashlib          # 6.3: підписи й шифрування довідника
import hmac
import json
import os
import hub_storage as storage
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

VERSION = "7.6.0"
APP_NAME = "AI Sync Hub"
IS_WIN = os.name == "nt"
HERE = os.path.dirname(os.path.abspath(__file__))
SYSTEM_DIR = "_system"

# Ролі папок: одна роль може стояти на кількох папках одразу — саме цього не вміла 4.5.
FOLDER_ROLES = {
    "workspace": "Робоча папка агента",
    "files": "Файли проєкту (читання й запис)",
    "readonly": "Тільки читання",
    "archive": "Архів (лише додавання)",
    "project": "Папка проєкту",
    "hidden": "Схована від агента",
}
ROLE_WRITE_BLOCKED = ("readonly", "hidden")     # ролі, у які хаб не дає писати агенту

CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WIN else 0
DETACHED_PROCESS = 0x00000008 if IS_WIN else 0


# ─────────────────────────────────────────────────────────────────────────────
#  Build інтерфейсу: за ним вікно й браузер розуміють, що UI оновився
UI_DIR = os.path.join(os.path.dirname(HERE), "ui")
_ui_build = {"key": "", "ts": 0.0}


_code_build = {"key": "", "ts": 0.0}


def code_build():
    """Відбиток серверного коду (Python): змінився — потрібен перезапуск програми."""
    now = time.time()
    if _code_build["key"] and now - _code_build["ts"] < 2.0:
        return _code_build["key"]
    h = hashlib.sha256()
    root = Path(__file__).resolve().parent
    files = 0
    try:
        for f in sorted(root.rglob("*.py")):
            if "__pycache__" in str(f):
                continue
            try:
                st = f.stat()
                h.update(f.name.encode("utf-8", "replace"))
                h.update(str(int(st.st_mtime)).encode())
                h.update(str(st.st_size).encode())
                files += 1
            except OSError:
                continue
    except OSError:
        pass
    key = "%s-%d" % (h.hexdigest()[:12], files)
    _code_build.update({"key": key, "ts": now})
    return key


def ui_build(max_age=1.0):
    """Короткий відбиток файлів `_system/ui` (шлях + розмір + mtime).

    Потрібен, щоб після правки CSS/JS відкрите вікно могло саме перезавантажити
    сторінку, а не показувати старий інтерфейс до перезапуску програми.
    """
    now = time.time()
    if _ui_build["key"] and now - _ui_build["ts"] < max_age:
        return _ui_build["key"]
    h = 0
    try:
        for root, dirs, files in os.walk(UI_DIR):
            dirs[:] = [d for d in dirs if d not in ("vendor", "__pycache__")]
            for name in sorted(files):
                if not name.endswith((".js", ".css", ".html", ".png", ".woff2")):
                    continue
                p = os.path.join(root, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                h = (h * 1000003 + hash((os.path.relpath(p, UI_DIR), st.st_size, int(st.st_mtime)))) & 0xFFFFFFFFFFFF
    except Exception:
        pass
    _ui_build["key"] = f"{h:x}"
    _ui_build["ts"] = now
    return _ui_build["key"]



# ─────────────────────────────────────────────────────────────────────────────
#  Profiles & paths
# ─────────────────────────────────────────────────────────────────────────────
class Paths:
    """Program settings stay in _system/data; all Hub agent files live under Agents.
    Tests belong to tests/; user-selected work folders are never imported.
    """

    def __init__(self, workspace_dir=HERE, profile=""):
        self.install_root = os.path.abspath(workspace_dir)
        self.workspace = self.install_root
        self.profile = profile
        from hub_data_locations import is_public_install
        self.public_install = is_public_install(self.install_root)
        sfx = f".{profile}" if profile else ""
        root = self.workspace
        self.code = HERE                                           # where hub_core.py lives (dev: flat; prod: _system\hub)
        self.system = os.path.join(root, SYSTEM_DIR)
        self.data = os.path.join(self.system, "data")
        self.instructions = os.path.join(self.system, "instructions")
        self.docs = os.path.join(self.system, "docs")
        self.assets = os.path.join(self.code, "assets")
        self.config = os.path.join(self.data, f"tunnel_config{sfx}.json")
        self.legacy_config = os.path.join(self.data, "tunnel_config.json")
        self.url_file = os.path.join(self.data, f"tunnel_url{sfx}.txt")
        self.logs = os.path.join(self.data, "logs")
        self.log_file = os.path.join(self.logs, f"hub{sfx}.log.jsonl")
        self.ext_dir = os.path.join(root, "arena_bridge_ext")
        if self.public_install:
            from hub_data_locations import UserLocations
            storage.ensure(isinstance(profile, str) and (not profile or
                           re.fullmatch(storage.PROFILE, profile) and not profile.endswith(".")),
                           "Invalid Hub profile")
            self.locations = UserLocations.discover(install_dir=self.install_root)
            self.locations.ensure_layout()
            storage.configure_public(self, self.locations, profile)
        else:
            storage.configure(self, root, profile)

    def instructions_file(self, name):
        """First existing copy of an instructions file (new layout → root → next to the code)."""
        for d in (self.instructions, self.workspace, self.code):
            fp = os.path.join(d, name)
            if os.path.exists(fp):
                return fp
        return os.path.join(self.instructions, name)


DEFAULT_DANGER_PATTERNS = [
    r"\bformat(\.com)?\b\s+[a-z]:",
    r"\b(rd|rmdir)\b.*(/s|-r)",
    r"\bdel\b.*(/s|/q)",
    r"remove-item\b.*(-recurse|-force)",
    r"\b(diskpart|bcdedit|cipher\s+/w|sfc\b|dism\b)",
    r"\breg(\.exe)?\s+(add|delete|import)\b",
    r"\b(shutdown|stop-computer|restart-computer|logoff)\b",
    r"netsh\s+(advfirewall|interface|wlan)\b",
    r"set-executionpolicy\b",
    r"\b(taskkill|stop-process)\b.*(explorer|winlogon|csrss|lsass|app\.pyw|pythonw)",
    r"-enc(odedcommand)?\s+[a-z0-9+/=]{40,}",
    r"(iwr|invoke-webrequest|curl|wget)\b.*\|\s*(iex|invoke-expression|cmd|powershell|python)",
    r"\b(new-localuser|net\s+user|net\s+localgroup)\b",
    r"schtasks\b.*/create",
    r"\bwmic\b.*(delete|call)",
    r"\bmklink\b|\bicacls\b.*(/grant|/deny)|\btakeown\b",
    # 4.4 — «щоб компʼютер не згорів»: навантажувальні тести, майнери, вічні цикли, служби/автозапуск/живлення/захист/резервні копії
    r"\b(prime95|furmark|occt|heavyload|stress-ng|cpuburn|linpack|y-cruncher|aida64|3dmark|xmrig|nicehash|phoenixminer|t-rex|lolminer)\b",
    r"(while\s*\(\s*(true|1|\$true)\s*\)|for\s*\(\s*;\s*;\s*\)|:\(\)\s*\{\s*:\|:&|%0\|%0|start\s+%0)",
    r"\b(sc(\.exe)?\s+(config|delete|stop|create)|net\s+stop|stop-service|set-service|new-service|remove-service)\b",
    r"\b(powercfg|msconfig|bcdedit|set-mppreference|add-mppreference|vssadmin\s+delete|wbadmin\s+delete|fsutil\s+(file\s+createnew|behavior))\b",
    r"(hklm|hkey_local_machine|currentversion\\run|winlogon|policies\\system)",
    r"\b(driverquery|pnputil\s+/(delete|remove)|devcon|dism\b.*/online|rundll32\b.*(powrprof|shell32,control_rundll))",
    r"\b(cipher\s+/w|sdelete|chkdsk\s+.*\/f|defrag\b)",
    r"\b(mountvol|subst|manage-bde|bitlocker)\b",
    r"\b(shutdown|restart|stop)-computer\b|\bshutdown\s+/[rsp]\b",
    r"(\binvoke-expression\b|\biex\b)\s*\(",
]

# Hard limits that keep the PC healthy no matter what an agent asks for
SAFETY_LIMITS = {
    "max_shell_timeout": 900,        # a single /api/shell call may wait at most 15 min
    "max_job_minutes": 120,          # background jobs are killed after 2 h unless the user raised the limit
    "max_running_jobs": 4,           # parallel background jobs
    "min_free_gb": 3.0,              # refuse uploads/writes that would leave less than this free on the drive
}

DEFAULT_CONFIG = {
    "bin_id": None,
    "bin_read_key": "",
    "directory_key_version": 1,
    "legacy_v3_bin_id": "",
    "legacy_v3_spare_bin_id": "",
    "legacy_v3_write_key": "",
    "legacy_v3_read_key": "",
    "legacy_v3_bin_protected": False,
    "legacy_v3_spare_protected": False,
    "agent_workspace": "",
    "custom_folders": [],
    "features": {"shell_access": True, "pip_install": True, "screenshots": True, "file_creation": True},
    "access_key": "",
    "accepting_connections": True,
    "approval_mode": "dangerous",          # off | dangerous | all
    "auto_permissions": False,            # local user switch: no approval prompts
    "danger_patterns": DEFAULT_DANGER_PATTERNS,
    "approval_timeout": 600,               # seconds a pending approval waits
    "safety": dict(SAFETY_LIMITS),         # 4.4: hard limits (shell timeout, job duration, parallel jobs, free disk)
    "stop_jobs_on_pause": True,            # 4.4: «Доступ вимкнено» also kills everything agents started through the hub
    "tunnel_provider": "none",             # auto | localtunnel | localhost.run | none
    "lt_subdomain": "",
    "publish_url": False,
    "notifications": True,
    "sound_approval": True,                 # 4.12: звук, коли ШІ просить доступ або ставить питання
    "sound_message": True,                  # 4.12: звук, коли ШІ надіслав повідомлення в чат
    "sound_question": True,                 # 5.2.2: окремий звук, коли ШІ ставить питання (раніше грав як «дозвіл»)
    "theme": "light",
    "judge_provider": "google",
    "accent": "blue",                       # blue | sky | violet | green | teal | orange | pink | red | mono
    "language": "auto",                     # auto (country opt-in or device region) | uk | en
    "log_keep_days": 14,
    "max_output_bytes": 400_000,
    # 4.9: чати з агентами (сторінка «Чат з агентом»)
    "active_chat": "",                      # який чат відкрито у вікні
    "chat_auto_clean": False,               # вимкнено, доки користувач не увімкне в налаштуваннях
    "chat_auto_clean_days": 30,             # скільки днів без активності тримати чат
    "team_panel_open": True,                # права панель-шухляда на сторінці «Команда»
    "team_panel_tab": "tasks",
    "team_panel_tab_index": 0,
    "team_panel_width": 372,
}


THEMES = ("light", "warm", "graphite", "dark", "system")


def normalize_theme(value):
    """Map retired automatic scheduling to the current Windows appearance."""
    return "system" if value == "kyiv" else value if value in THEMES else "light"


class Config:
    def __init__(self, paths: "Paths"):
        self.paths = paths
        self._lock = threading.RLock()
        self._directory_lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        src = self.paths.config if os.path.exists(self.paths.config) else self.paths.legacy_config
        public = bool(getattr(self.paths, "public_install", False))
        config_exists = os.path.exists(src) or (public and os.path.lexists(src))
        # The clean public installation starts in the requested dark theme.
        # Do not overwrite values (or migrate appearance) in existing profiles.
        if public and not config_exists:
            cfg["theme"] = "dark"
            cfg["icon_variant"] = "slate"
        if config_exists:
            try:
                if public:
                    storage.folder(Path(src).parent)
                    storage.plain(src)
                with open(src, "r", encoding="utf-8") as f:
                    data = storage.remap(self.paths, json.load(f))
                if public and not isinstance(data, dict):
                    raise ValueError("Invalid Hub settings")
                if isinstance(data, dict):
                    for k, v in data.items():
                        if k == "features" and isinstance(v, dict):
                            cfg["features"].update(v)
                        else:
                            cfg[k] = v
            except Exception as e:
                if public:
                    raise RuntimeError("Public Hub settings unavailable; no replacement made") from e
                print(f"config load error: {e}")
        if not isinstance(cfg.get("custom_folders"), list):
            cfg["custom_folders"] = []
        if not isinstance(cfg.get("danger_patterns"), list) or not cfg["danger_patterns"]:
            cfg["danger_patterns"] = list(DEFAULT_DANGER_PATTERNS)
        changed = False
        theme = normalize_theme(cfg.get("theme"))
        if cfg.get("theme") != theme:
            cfg["theme"] = theme
            changed = True
        if cfg.get("language") not in ("auto", "uk", "en"):
            cfg["language"] = "uk" if cfg.get("language") == "ru" else "auto"
            changed = True
        # 6.3: безпека — віддалене керування, прихована картка, сіль підписів, історія ключів
        for _k, _v in (("remote_lock", True), ("hide_directory_card", False), ("security_salt", ""),
                       ("key_history", []), ("invite_show_key", True)):
            if _k not in cfg:
                cfg[_k] = _v
                changed = True
        if not cfg.get("access_key"):
            cfg["access_key"] = secrets.token_hex(16)
            changed = True
        if not cfg.get("lt_subdomain"):
            cfg["lt_subdomain"] = "hub-" + secrets.token_hex(3)
            changed = True
        # Missing legacy flags do not authorize resetting a restored profile.
        # Retire these migrations in the same save so a rollback is safe too.
        for flag in ("chats_v49_done", "migrated_53", "cleanup_54", "ui_54",
                     "replies_moved_55", "migrated_57", "bridge_clean_57",
                     "accent_fix_59", "folders_clean_60"):
            if not cfg.get(flag):
                cfg[flag] = True
                changed = True
        if changed or not os.path.exists(self.paths.config):
            self.data = cfg
            self.save()
        return cfg

    def save(self):
        with self._lock:
            tmp = self.paths.config + ".tmp"
            if getattr(self.paths, "public_install", False):
                storage.folder(Path(self.paths.config).parent)
                for item in (self.paths.config, tmp):
                    if os.path.lexists(item):
                        storage.plain(item)
                        storage.ensure(Path(item).is_file(), "Hub settings path is not an ordinary file")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(storage.remap(self.paths, self.data, exporting=True), f, indent=4, ensure_ascii=False)
            os.replace(tmp, self.paths.config)

    def get(self, key, default=None):
        with self._lock:
            return self.data.get(key, default)

    def set(self, key, value, save=True):
        with self._lock:
            self.data[key] = normalize_theme(value) if key == "theme" else value
            if save:
                self.save()

    def feature(self, name):
        # 6.5: базові можливості (команди, файли, скриншоти, pip) завжди увімкнені — перемикачі прибрано з налаштувань;
        # що саме агент може робити без запиту, вирішує рівень доступу конкретного чату.
        if name in DEFAULT_CONFIG["features"]:
            return True
        return bool((self.get("features") or {}).get(name, False))


# ─────────────────────────────────────────────────────────────────────────────
#  Folders (categories) & safe paths
# ─────────────────────────────────────────────────────────────────────────────
class PathError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Folders:
    def __init__(self, config: Config, paths: Paths):
        self.config, self.paths = config, paths
        self.mapping = {}
        self.names = {}
        self.roles = {}
        self.agent_workspace = ""
        self.rebuild()

    def rebuild(self):
        mapping = {"received_files": self.paths.received}
        names = {"received_files": "Отримані файли"}
        # 4.9: папка чатів з агентами — видна у «Файли й папки», її теж можна дати агенту
        try:
            chats_root = getattr(self.paths, "chats_root", "")
            if chats_root:
                os.makedirs(chats_root, exist_ok=True)
                mapping["chats"] = os.path.abspath(chats_root)
                names["chats"] = "Чати з агентами"
        except Exception:
            pass
        for f in self.config.get("custom_folders") or []:
            cid, cpath = f.get("id"), f.get("path")
            if cid and cpath:
                mapping[cid] = os.path.abspath(cpath)
                names[cid] = f.get("name") or cid
        ws = self.config.get("agent_workspace") or ""
        if ws and os.path.isdir(ws):
            self.agent_workspace = os.path.abspath(ws)
        elif self.config.get("custom_folders"):
            self.agent_workspace = os.path.abspath(self.config.get("custom_folders")[0]["path"])
        else:
            self.agent_workspace = ""
        if self.agent_workspace:
            mapping["agent_workspace"] = self.agent_workspace
            mapping["workspace"] = self.agent_workspace
            names.setdefault("agent_workspace", "Робоча папка агента")
            names.setdefault("workspace", "Робоча папка агента")
        # Legacy connection directories are not Hub folders or automatic grants.
        roles = dict(self.config.get("folder_roles") or {})
        roles.setdefault("received_files", "files")
        if self.agent_workspace:
            roles.setdefault("agent_workspace", "workspace")
        self.roles = {c: r for c, r in roles.items() if c in mapping or c in ("agent_workspace", "workspace")}
        self.mapping, self.names = mapping, names

    def safe(self, category, relative=""):
        if category not in self.mapping:
            raise PathError(f"Невідома категорія «{category}». Доступні: {list(self.mapping)}", 400)
        base = os.path.abspath(self.mapping[category])
        rel = (relative or "").replace("\\", "/").strip("/")
        full = os.path.abspath(os.path.join(base, rel))
        if full != base and not full.startswith(base + os.sep):
            raise PathError("Шлях виходить за межі дозволеної папки", 403)
        real_base, real_full = os.path.realpath(base), os.path.realpath(full)      # 6.3: посилання не обходять межу
        if real_full != real_base and not real_full.startswith(real_base + os.sep):
            raise PathError("Шлях веде за межі дозволеної папки через посилання", 403)
        if storage.protected(self.paths, real_full):
            raise PathError("Це приватні дані AI Sync Hub", 403)
        return full

    def describe(self):
        out = {}
        for cid, p in self.mapping.items():
            out[cid] = {"name": self.names.get(cid, cid), "path": p, "exists": os.path.isdir(p), "role": self.role(cid)}
        return out

    # ── ролі папок (4.6): одну роль можна поставити на скільки завгодно папок ──
    def role(self, cid):
        """Роль папки: workspace | files | readonly | archive | project | hidden."""
        if cid in ("workspace",):
            cid = "agent_workspace"
        r = (self.roles or {}).get(cid)
        if not r:
            if cid == "agent_workspace":
                r = "workspace"
            elif str(self.names.get(cid, cid)).startswith("Проєкт:"):
                r = "project"
            else:
                r = "files"
        return r

    def role_name(self, cid):
        return FOLDER_ROLES.get(self.role(cid), self.role(cid))

    def set_role(self, cid, role, save=True):
        """Поставити роль папці. Кілька папок можуть мати однакову роль (напр. дві робочі)."""
        if cid == "workspace":
            cid = "agent_workspace"
        if cid not in self.mapping:
            raise PathError(f"Невідома категорія «{cid}»", 404)
        if role not in FOLDER_ROLES:
            raise PathError(f"Невідома роль «{role}». Доступні: {list(FOLDER_ROLES)}", 400)
        roles = dict(self.config.get("folder_roles") or {})
        roles[cid] = role
        self.config.set("folder_roles", roles, save=save)
        self.rebuild()
        return self.role(cid)

    def set_roles(self, cids, role):
        """Одна дія — багато папок (масове призначення ролі)."""
        roles = dict(self.config.get("folder_roles") or {})
        done = []
        for cid in cids:
            key = "agent_workspace" if cid == "workspace" else cid
            if key in self.mapping and role in FOLDER_ROLES:
                roles[key] = role
                done.append(key)
        self.config.set("folder_roles", roles)
        self.rebuild()
        return done

    def writable(self, cid):
        """Чи можна агенту писати в цю папку (роль readonly/hidden — ні)."""
        return self.role(cid) not in ROLE_WRITE_BLOCKED

    def folder_notes(self):
        """Короткий опис папок із ролями — саме те, що агент бачить у брифі."""
        out = []
        for cid, p in sorted(self.mapping.items()):
            if cid == "workspace":
                continue
            out.append({"category": cid, "name": self.names.get(cid, cid), "path": p, "role": self.role(cid),
                        "role_name": self.role_name(cid), "writable": self.writable(cid)})
        return out

    def add(self, name, path, cid_hint=None, role=None):
        path = os.path.abspath(path)
        if not os.path.isdir(path):
            raise PathError("Папки не існує", 400)
        # 6.0: та сама папка вже була (схована зі списку) — просто показуємо її знову
        folders = list(self.config.get("custom_folders") or [])
        for f in folders:
            if os.path.normcase(os.path.abspath(f.get("path") or "")) == os.path.normcase(path):
                if f.get("hidden"):
                    f["hidden"] = False
                    self.config.set("custom_folders", folders)
                    self.rebuild()
                return f["id"]
        base = re.sub(r"[^a-z0-9_]+", "_", (cid_hint or name or os.path.basename(path)).lower()).strip("_") or "folder"
        cid, n = base, 2
        while cid in self.mapping:
            cid, n = f"{base}{n}", n + 1
        folders = list(self.config.get("custom_folders") or [])
        folders.append({"id": cid, "name": name or os.path.basename(path), "path": path})
        self.config.set("custom_folders", folders)
        if not self.config.get("agent_workspace"):
            self.config.set("agent_workspace", path)
        if role in FOLDER_ROLES:
            roles = dict(self.config.get("folder_roles") or {})
            roles[cid] = role
            self.config.set("folder_roles", roles)
        self.rebuild()
        return cid

    def remove(self, cid):
        folders = [f for f in (self.config.get("custom_folders") or []) if f.get("id") != cid]
        self.config.set("custom_folders", folders)
        if self.config.get("agent_workspace") and not any(os.path.abspath(f["path"]) == os.path.abspath(self.config.get("agent_workspace")) for f in folders):
            self.config.set("agent_workspace", folders[0]["path"] if folders else "")
        self.rebuild()

    def set_workspace(self, path):
        self.config.set("agent_workspace", os.path.abspath(path) if path else "")
        self.rebuild()
        if self.agent_workspace:
            self.set_role("agent_workspace", "workspace")


# ─────────────────────────────────────────────────────────────────────────────
#  Action log (JSONL + in-memory ring + listeners)
# ─────────────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
#  Action log (JSONL + in-memory ring + listeners)
# ─────────────────────────────────────────────────────────────────────────────
class ActionLog:
    KINDS = ("api", "shell", "job", "file", "message", "approval", "tunnel", "system", "error", "security")

    def __init__(self, paths: Paths, keep_days=14):
        self.paths = paths
        self.keep_days = keep_days
        self._lock = threading.Lock()
        self.ring = []
        self.listeners = []
        if storage.diagnostics():
            self._load_recent()

    def _load_recent(self):
        try:
            with open(self.paths.log_file, "r", encoding="utf-8") as f:
                lines = f.readlines()[-500:]
            for ln in lines:
                try:
                    self.ring.append(json.loads(ln))
                except Exception:
                    pass
        except FileNotFoundError:
            pass

    def add(self, kind, text, status="ok", **extra):
        rec = {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "kind": kind if kind in self.KINDS else "system", "text": str(text)[:2000], "status": status}
        rec.update({k: v for k, v in extra.items() if v is not None})
        with self._lock:
            self.ring.append(rec)
            if len(self.ring) > 2000:
                del self.ring[:500]
            storage.record(self.paths.log_file, rec)
        for cb in list(self.listeners):
            try:
                cb(rec)
            except Exception:
                pass
        return rec

    def recent(self, limit=300, kind=None, query=""):
        with self._lock:
            items = list(self.ring)
        if kind:
            items = [r for r in items if r.get("kind") == kind]
        if query:
            q = query.lower()
            items = [r for r in items if q in json.dumps(r, ensure_ascii=False).lower()]
        return items[-limit:]

    def clear(self):
        with self._lock:
            self.ring.clear()
            try:
                if os.path.isfile(self.paths.log_file):
                    storage.plain(self.paths.log_file)
                    open(self.paths.log_file, "w", encoding="utf-8").close()
            except Exception:
                pass

    def prune(self):
        """Keep only the configured recent debug history, if explicitly enabled."""
        if not storage.diagnostics() or not os.path.isfile(self.paths.log_file):
            return
        try:
            storage.plain(self.paths.log_file)
            cutoff = time.time() - self.keep_days * 86400
            keep = []
            with open(self.paths.log_file, "r", encoding="utf-8") as f:
                for ln in f:
                    try:
                        rec = json.loads(ln)
                        if datetime.strptime(rec["ts"], "%Y-%m-%d %H:%M:%S").timestamp() >= cutoff:
                            keep.append(ln)
                    except Exception:
                        pass
            with open(self.paths.log_file, "w", encoding="utf-8") as f:
                f.writelines(keep)
        except FileNotFoundError:
            pass
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
#  Messages (chat between user and agent)
# ─────────────────────────────────────────────────────────────────────────────
class Messages:
    STATUSES = ("pending", "read", "in_progress", "completed", "cancelled")

    def __init__(self, paths: Paths, folders: Folders, log: ActionLog, chats=None):
        self.paths, self.folders, self.log = paths, folders, log
        self.chats = chats                     # 4.9: сховище повідомлень — реєстр чатів
        self._lock = threading.RLock()
        self.listeners = []
        self.items = self._load()
        self.sequence_file = os.path.join(paths.agent_data, "messages.sequence.json")
        self._last_id = max((int(m.get("id") or 0) for m in self.items), default=0)
        try:
            with open(self.sequence_file, "r", encoding="utf-8") as f:
                self._last_id = max(self._last_id, int(json.load(f).get("last_id") or 0))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            pass

    # ── 4.9: адаптер над реєстром чатів ─────────────────────────────────────
    def attach(self, chats):
        """Після створення Chats усі повідомлення живуть у чатах (окремо для кожного)."""
        self.chats = chats
        return self

    def _chats(self):
        return self.chats if self.chats is not None else None

    def _current_chat(self):
        ch = self._chats()
        if ch is None:
            return None
        active = ch.get(str(ch.config.get("active_chat") or ""))
        if active and not active.get("archived"):
            return active
        live = [c for c in ch.all() if not c.get("archived")]
        return live[0] if live else None

    def _flat(self):
        """Усі повідомлення всіх чатів одним списком (для сумісності зі старим API)."""
        ch = self._chats()
        if ch is None:
            return self.all_legacy()
        out = []
        for c in ch.all():
            name = c.get("name")
            for m in ch.messages(c["id"]):
                row = dict(m)
                row.update({"chat": c["id"], "chat_name": name, "chat_code": c.get("code")})
                out.append(row)
        out.sort(key=lambda m: m.get("ts") or 0)
        return out

    def _find(self, mid, chat=None):
        """Знайти повідомлення за id (у межах чату, якщо він заданий)."""
        ch = self._chats()
        if ch is None:
            return None, self.get_legacy(mid)
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            return None, None
        order = []
        if chat:
            order.append(chat)
        cur = self._current_chat()
        if cur:
            order.append(cur["id"])
        order += [c["id"] for c in ch.all()]
        seen = set()
        for cid in order:
            if not cid or cid in seen or not ch.get(cid):
                continue
            seen.add(cid)
            for m in ch.messages(cid):
                if int(m.get("id") or 0) == mid:
                    return cid, m
        return None, None

    def _load(self):
        if os.path.exists(self.paths.messages):
            try:
                with open(self.paths.messages, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    return storage.remap(self.paths, data)
            except Exception as e:
                self.log.add("error", f"messages.json пошкоджено: {e}", "error")
        return []

    def save(self):
        with self._lock:
            tmp = self.paths.messages + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(storage.remap(self.paths, self.items, exporting=True), f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.paths.messages)
        self.sync_tasks_file()

    def _emit(self, event, msg):
        for cb in list(self.listeners):
            try:
                cb(event, msg)
            except Exception:
                pass

    def all(self):
        if self._chats() is not None:
            return self._flat()
        return self.all_legacy()

    def all_legacy(self):
        with self._lock:
            return list(self.items)

    def get(self, mid, chat=None):
        _cid, m = self._find(mid, chat)
        return m

    def get_legacy(self, mid):
        with self._lock:
            return next((m for m in self.items if m.get("id") == mid), None)

    def add(self, text, sender="user", reply_to=None, status=None, attachments=None, chat=None):
        ch = self._chats()
        if ch is not None:
            target = chat or ((self._current_chat() or {}).get("id"))
            if not target:
                raise ValueError("Чат не вибрано: створіть чат у програмі (сторінка «Чат з агентом»)")
            m = ch.add_message(target, text, sender="ai" if sender not in ("user",) else "user",
                               reply_to=reply_to, attachments=attachments, via="api", status=status)
            self.log.add("message", f"{'Користувач' if m['sender'] == 'user' else 'Агент'} #{m['id']} ({target}): {text[:120]}")
            return m
        with self._lock:
            new_id = max(self._last_id, max((int(m.get("id") or 0) for m in self.items), default=0)) + 1
            self._last_id = new_id
            msg = {"id": new_id, "sender": sender, "text": text, "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "status": status or ("pending" if sender == "user" else "completed"), "read_at": None, "reply_to": reply_to,
                   "attachments": attachments or []}
            if sender == "ai" and reply_to:
                for m in self.items:
                    if m.get("id") == reply_to and m.get("status") != "completed":
                        m["status"] = "completed"
                        self._emit("updated", m)
            self.items.append(msg)
            self.save()
            try:
                os.makedirs(os.path.dirname(self.sequence_file), exist_ok=True)
                tmp_seq = self.sequence_file + ".tmp"
                with open(tmp_seq, "w", encoding="utf-8") as f:
                    json.dump({"last_id": self._last_id}, f)
                os.replace(tmp_seq, self.sequence_file)
            except OSError as e:
                self.log.add("message", f"Не вдалося зберегти лічильник повідомлень: {e}", "warn")
        self._emit("added", msg)
        self.log.add("message", f"{'Користувач' if sender == 'user' else 'Агент'} #{new_id}: {text[:120]}")
        return msg

    def set_status(self, mid, status, reply=None, chat=None):
        if status not in self.STATUSES:
            raise ValueError("Невідомий статус")
        ch = self._chats()
        if ch is not None:
            cid, _m = self._find(mid, chat)
            if not cid:
                return None
            return ch.set_status(cid, mid, status, reply)
        with self._lock:
            m = self.get(mid)
            if not m:
                return None
            m["status"] = status
            if status == "read" and not m.get("read_at"):
                m["read_at"] = datetime.now().strftime("%H:%M:%S")
            if reply:
                m["reply"] = reply
            self.save()
        self._emit("updated", m)
        return m

    def mark_read(self, only_pending=True, chat=None):
        ch = self._chats()
        if ch is not None:
            cid = chat or ((self._current_chat() or {}).get("id"))
            changed = []
            if cid:
                for m in ch.messages(cid):
                    if m.get("sender") == "user" and m.get("status") == "pending":
                        ch.set_status(cid, m["id"], "read")
                        changed.append(m)
                ch.mark_read(cid)
            return changed
        changed = []
        with self._lock:
            for m in self.items:
                if m.get("sender") == "user" and m.get("status") == "pending":
                    m["status"] = "read"
                    m["read_at"] = datetime.now().strftime("%H:%M:%S")
                    changed.append(m)
            if changed:
                self.save()
        for m in changed:
            self._emit("updated", m)
        return changed

    def edit_user(self, mid, text, chat=None):
        text = str(text or "").strip()
        if not text:
            raise ValueError("Текст повідомлення не може бути порожнім")
        ch = self._chats()
        if ch is not None:
            cid, m = self._find(mid, chat)
            if not cid:
                return None
            if m.get("sender") != "user":
                raise ValueError("Можна редагувати лише власні повідомлення")
            m = ch.edit_message(cid, mid, text)
            self.log.add("message", f"Користувач відредагував повідомлення #{mid} у чаті {cid}")
            return m
        with self._lock:
            m = self.get(mid)
            if not m:
                return None
            if m.get("sender") != "user":
                raise ValueError("Можна редагувати лише власні повідомлення")
            m["text"] = text
            m["edited_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            # An edit is a new instruction: place it back in the agent's unread queue.
            m["status"] = "pending"
            m["read_at"] = None
            self.save()
        self._emit("updated", m)
        self.log.add("message", f"Користувач відредагував повідомлення #{mid}")
        return m

    def delete_user_unread(self, mid, chat=None):
        ch = self._chats()
        if ch is not None:
            cid, m = self._find(mid, chat)
            if not cid:
                return None
            if m.get("sender") != "user":
                raise ValueError("Можна видалити лише власне повідомлення")
            if m.get("status") not in ("pending", "sent") or m.get("read_at"):
                raise ValueError("Агент уже прочитав це повідомлення — видалення недоступне")
            ch.delete_message(cid, mid)
            self.log.add("message", f"Користувач видалив непрочитане повідомлення #{mid} у чаті {cid}")
            return m
        with self._lock:
            m = self.get(mid)
            if not m:
                return None
            if m.get("sender") != "user":
                raise ValueError("Можна видалити лише власне повідомлення")
            if m.get("status") != "pending" or m.get("read_at"):
                raise ValueError("Агент уже прочитав це повідомлення — видалення недоступне")
            self.items = [x for x in self.items if x.get("id") != mid]
            self.save()
        self._emit("deleted", {"id": mid})
        self.log.add("message", f"Користувач видалив непрочитане повідомлення #{mid}")
        return m

    def delete(self, mid, chat=None):
        ch = self._chats()
        if ch is not None:
            cid, _m = self._find(mid, chat)
            if cid:
                ch.delete_message(cid, mid)
            return
        with self._lock:
            before = len(self.items)
            self.items = [m for m in self.items if m.get("id") != mid]
            if len(self.items) != before:
                self.save()
        self._emit("deleted", {"id": mid})

    def clear(self, chat=None):
        ch = self._chats()
        if ch is not None:
            cid = chat or ((self._current_chat() or {}).get("id"))
            if cid:
                ch.clear(cid)
            return
        with self._lock:
            self.items = []
            self.save()
        self._emit("cleared", {})

    def pending_count(self):
        return sum(1 for m in self.all() if m.get("sender") == "user" and m.get("status") in ("pending", "read", "in_progress"))

    def sync_tasks_file(self):
        ws = self.folders.agent_workspace
        if not ws or not os.path.isdir(ws):
            return
        try:
            msgs = self.all()
            chats = self._chats()
            with open(os.path.join(ws, "ai_tasks.json"), "w", encoding="utf-8") as f:
                json.dump(msgs, f, indent=2, ensure_ascii=False)
            lines = ["=" * 60, f"   {APP_NAME} {VERSION} — ПОТОЧНІ ВКАЗІВКИ ДЛЯ ШІ АГЕНТА", "=" * 60,
                     f"Головна робоча папка: {ws}", f"Оновлено: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", "-" * 60, "ПАПКИ (категорії API):"]
            if chats is not None:
                lines.append("-" * 60)
                lines.append("ЧАТИ З АГЕНТАМИ (у кожного — власний id і власна історія):")
                for c in chats.all(include_archived=False):
                    arena = (c.get("arena") or {}).get("chat_id") or "не повʼязано"
                    lines.append(f"  • [{c['id']}] {c.get('name')} — код {c.get('code')}, arena: {arena}")
                    lines.append(f"      папка чату: {c.get('folder')}")
                    for f in chats.folder_names(c):
                        lines.append(f"      доступ: [{f['category']}] {f['name']} -> {f['path']}")
            for cid, info in self.folders.describe().items():
                lines.append(f"  • [{cid}] {info['name']}: {info['path']}")
            lines.append("-" * 60)
            active = [m for m in msgs if m.get("sender") == "user" and m.get("status") in ("pending", "read", "in_progress")]
            lines.append("Активних завдань немає." if not active else f"АКТИВНІ ЗАВДАННЯ ({len(active)}):")
            for m in active:
                lines.append(f"[#{m['id']}] {m.get("timestamp") or "-"} — {m['status'].upper()}")
                for a in m.get("attachments") or []:
                    lines.append(f"   вкладення: {a.get('name')} -> {a.get('path')}")
                lines.append(f"   {m.get('text')}")
            lines.append("")
            lines.append("--- ОСТАННІ ПОВІДОМЛЕННЯ ---")
            for m in msgs[-20:]:
                who = "Користувач" if m.get("sender") == "user" else "Агент"
                lines.append(f"[{m.get("timestamp") or "-"}] {who} (#{m['id']}, {m.get('status')}): {m.get('text')}")
            with open(os.path.join(ws, "ai_tasks.txt"), "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception as e:
            self.log.add("error", f"Не вдалося записати ai_tasks: {e}", "error")


# ─────────────────────────────────────────────────────────────────────────────
#  Approvals (dangerous actions wait for a click in the window)
# ─────────────────────────────────────────────────────────────────────────────
class LaunchHooks:
    """6.6: явні хуки навколо запуску задачі — замість ланцюга перереєстрацій маршруту.

    Досі /api/v5/launch реєстрували по черзі різні модулі повторно: кожен
    знаходив попередній маршрут у роутері, ВИДАЛЯВ його й ставив свій обгорнутий.
    Працювало, але якщо один модуль не зареєструється (виняток при імпорті),
    ланцюг рвався тихо, і частина логіки просто зникала.

    Тепер базовий обробник один; модулі лише додають функції в ці списки.
    """

    def __init__(self):
        self.before = []          # fn(hub, body) -> body | None (None = скасувати)
        self.after = []           # fn(hub, body, result) -> result | None
        self._lock = threading.Lock()

    def add_before(self, fn, name=""):
        with self._lock:
            self.before.append((name or getattr(fn, "__name__", "hook"), fn))
        return fn

    def add_after(self, fn, name=""):
        with self._lock:
            self.after.append((name or getattr(fn, "__name__", "hook"), fn))
        return fn

    def run_before(self, hub, body):
        for name, fn in list(self.before):
            try:
                out = fn(hub, body)
                if out is not None:
                    body = out
            except Exception as e:
                try:
                    hub.log.add("system", f"launch-хук «{name}» (до запуску) впав: {e}", "warn")
                except Exception:
                    pass
        return body

    def run_after(self, hub, body, result):
        for name, fn in list(self.after):
            try:
                out = fn(hub, body, result)
                if out is not None:
                    result = out
            except Exception as e:
                try:
                    hub.log.add("system", f"launch-хук «{name}» (після запуску) впав: {e}", "warn")
                except Exception:
                    pass
        return result

    def snapshot(self):
        return {"before": [n for n, _ in self.before], "after": [n for n, _ in self.after]}


class Approvals:
    def __init__(self, config: Config, log: ActionLog):
        self.config, self.log = config, log
        self._lock = threading.Lock()
        self.items = {}
        self.listeners = []
        self.auto_until = 0.0      # "allow everything until" timestamp (set from the window)

    def _emit(self, rec):
        for cb in list(self.listeners):
            try:
                cb(rec)
            except Exception:
                pass

    def is_dangerous(self, text):
        t = (text or "").lower()
        for pat in self.config.get("danger_patterns") or []:
            try:
                if re.search(pat, t, re.I | re.S):
                    return pat
            except re.error:
                continue
        return None

    def needs_approval(self, kind, text):
        """kind: shell|delete|process. Returns (needed: bool, reason: str)."""
        if self.config.get("auto_permissions", False):
            return False, ""
        mode = self.config.get("approval_mode") or "dangerous"
        if mode == "off" or time.time() < self.auto_until:
            return False, ""
        if mode == "all":
            return True, "режим «усе підтверджувати»"
        if kind == "process":
            return True, "завершення процесу"
        if kind == "delete":
            return False, ""
        pat = self.is_dangerous(text)
        return (True, f"небезпечний шаблон: {pat}") if pat else (False, "")

    def create(self, kind, text, detail="", runner=None):
        rec = {"id": uuid.uuid4().hex[:10], "kind": kind, "text": text, "detail": detail, "created": time.time(),
               "state": "pending", "result": None, "expires": time.time() + float(self.config.get("approval_timeout") or 600)}
        with self._lock:
            self.items[rec["id"]] = rec
            rec["_runner"] = runner
        self.log.add("approval", f"Запит на дозвіл ({kind}): {text[:160]}", "pending", approval=rec["id"])
        self._emit(rec)
        return rec

    def public(self, rec):
        if not rec:
            return None
        if rec["state"] == "pending" and time.time() > rec["expires"]:
            rec["state"] = "expired"
        return {k: v for k, v in rec.items() if not k.startswith("_")}

    def get(self, aid):
        with self._lock:
            return self.items.get(aid)

    def pending(self):
        with self._lock:
            return [self.public(r) for r in self.items.values() if r["state"] == "pending" and time.time() <= r["expires"]]

    def decide(self, aid, approve, by="user"):
        rec = self.get(aid)
        if not rec or rec["state"] != "pending":
            return rec
        rec["state"] = "approved" if approve else "denied"
        rec["decided"] = time.time()
        self.log.add("approval", f"{'Дозволено' if approve else 'Відхилено'} ({by}): {rec['text'][:160]}", "ok" if approve else "denied", approval=aid)
        self._emit(rec)
        if approve and rec.get("_runner"):
            def run():
                try:
                    rec["result"] = rec["_runner"]()
                except Exception as e:
                    rec["result"] = {"error": str(e)}
                rec["state"] = "done"
                self._emit(rec)
            threading.Thread(target=run, daemon=True).start()
        return rec

    def set_auto_permissions(self, enabled):
        """Only the local settings UI calls this; never expose an agent API setter."""
        enabled = bool(enabled)
        if not enabled:
            self.auto_until = 0.0
        self.config.set("auto_permissions", enabled)
        self.log.add("approval", "Авторежим без підтверджень: " + ("увімкнено" if enabled else "вимкнено"), "warn" if enabled else "ok")
        if enabled:
            for rec in self.pending():
                self.decide(rec["id"], True, by="авторежим користувача")

    def allow_all_for(self, seconds):
        self.auto_until = time.time() + seconds
        self.log.add("approval", f"Усе дозволено без запитів на {int(seconds // 60)} хв", "ok")

    def cleanup(self):
        with self._lock:
            old = [k for k, r in self.items.items() if time.time() - r["created"] > 86400]
            for k in old:
                self.items.pop(k, None)


# ─────────────────────────────────────────────────────────────────────────────
#  Shell execution & background jobs (never block the API loop, never inherit pipes)
# ─────────────────────────────────────────────────────────────────────────────
def _oem_decode(data: bytes) -> str:
    if not data:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    enc = "cp1251"
    if IS_WIN:
        try:
            enc = f"cp{ctypes.windll.kernel32.GetOEMCP()}"
        except Exception:
            pass
    try:
        return data.decode(enc, errors="replace")
    except Exception:
        return data.decode("utf-8", errors="replace")


def build_command(command, shell="cmd"):
    """Return (args, use_shell). shell: cmd | powershell | none/False/list."""
    if isinstance(command, list):
        return command, False
    if shell in (True, "cmd", "", None):
        return command, True
    if shell in ("powershell", "ps", "pwsh"):
        script = "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); $ProgressPreference='SilentlyContinue'; " + command
        enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        exe = "pwsh" if shell == "pwsh" else "powershell"
        return [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc], False
    if shell in ("python",):
        return [sys.executable, "-X", "utf8", "-c", command], False
    return command, False


def kill_tree(pid):
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=15)
        else:
            os.killpg(os.getpgid(pid), 9)
    except Exception:
        try:
            os.kill(pid, 9)
        except Exception:
            pass


def run_command(command, shell="cmd", timeout=60, cwd=None, env=None, max_bytes=400_000, on_start=None, output_dir=None):
    """Blocking run with file-backed stdio (grand-children can't hold our pipes open) and tree-kill on timeout."""
    args, use_shell = build_command(command, shell)
    t0 = time.time()
    if output_dir:
        storage.folder(output_dir)
    out_f = tempfile.TemporaryFile(dir=output_dir)
    err_f = tempfile.TemporaryFile(dir=output_dir)
    full_env = os.environ.copy()
    full_env.setdefault("PYTHONIOENCODING", "utf-8")
    full_env.setdefault("PYTHONUTF8", "1")
    if env:
        full_env.update({str(k): str(v) for k, v in env.items()})
    try:
        proc = subprocess.Popen(args, shell=use_shell, stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f, cwd=cwd or None, env=full_env,
                                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, start_new_session=not IS_WIN)
    except Exception as e:
        return {"returncode": -1, "stdout": "", "stderr": f"Не вдалося запустити: {e}", "timed_out": False, "duration": 0.0}
    if on_start:
        try:
            on_start(proc)
        except Exception:
            pass
    timed_out = False
    try:
        proc.wait(timeout=timeout if timeout and timeout > 0 else None)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_tree(proc.pid)
        try:
            proc.wait(timeout=10)
        except Exception:
            pass

    def read(f):
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read()
        text = _oem_decode(data)
        if size > max_bytes:
            # 6.6: агент бачив лише «обрізано N байт» і не міг дізнатись, що було ДАЛІ,
            # тому починав повторювати ту саму команду. Тепер обрізаний хвіст
            # зберігається у файл і шлях повертається агенту — він читає його через `read`.
            saved = ""
            try:
                if not output_dir:
                    raise ValueError("No private output store")
                outdir = output_dir
                storage.prune(outdir, storage.CMD_FILES)
                name = "cmd-%s-%s.log" % (time.strftime("%H%M%S"), secrets.token_hex(3))
                saved = os.path.join(outdir, name)
                with open(saved, "xb") as fh:
                    fh.seek(0)
                    fh.write(data)
            except Exception:
                saved = ""
            text = (f"…[показано останні {max_bytes // 1024} КБ із {size // 1024} КБ;"
                    + (f" повний хвіст: {saved}" if saved else " повний вивід недоступний")
                    + "]…\n") + text
        return text, size

    out, out_size = read(out_f)
    err, err_size = read(err_f)
    out_f.close(); err_f.close()
    return {"returncode": proc.returncode if not timed_out else -9, "stdout": out, "stderr": err, "timed_out": timed_out,
            "duration": round(time.time() - t0, 2), "stdout_bytes": out_size, "stderr_bytes": err_size, "pid": proc.pid}


def start_detached(command, shell="cmd", cwd=None):
    """Launch and forget (GUI apps, servers). No pipes, no console, own process group."""
    args, use_shell = build_command(command, shell)
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS if IS_WIN else 0
    proc = subprocess.Popen(args, shell=use_shell, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            cwd=cwd or None, creationflags=flags, start_new_session=not IS_WIN, close_fds=True)
    return proc.pid


class Jobs:
    """Background commands with files for output; poll by id."""

    def __init__(self, paths: Paths, log: ActionLog, max_bytes=400_000):
        self.paths, self.log, self.max_bytes = paths, log, max_bytes
        self._lock = threading.Lock()
        self.items = {}

    def running(self):
        return [r for r in self.items.values() if r["state"] == "running"]

    def kill_all(self, reason="зупинено користувачем"):
        """Stop every running background job (access switched off, hub shutting down)."""
        n = 0
        for r in list(self.items.values()):
            if r["state"] == "running" and r.get("pid"):
                r["_killed"] = True
                kill_tree(r["pid"])
                n += 1
        if n:
            self.log.add("job", f"Зупинено фонових завдань: {n} ({reason})", "warn")
        return n

    def start(self, command, shell="cmd", timeout=0, cwd=None, name="", max_minutes=None):
        if max_minutes:
            cap = int(max_minutes) * 60
            timeout = min(timeout, cap) if timeout and timeout > 0 else cap
        jid = uuid.uuid4().hex[:10]
        rec = {"id": jid, "name": name or str(command)[:60], "command": command if isinstance(command, str) else " ".join(command), "shell": shell,
               "cwd": cwd, "state": "running", "started": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "t0": time.time(), "pid": None,
               "returncode": None, "timed_out": False, "duration": None, "out": os.path.join(self.paths.jobs_dir, f"{jid}.out"), "err": os.path.join(self.paths.jobs_dir, f"{jid}.err")}
        with self._lock:
            self.items[jid] = rec
        self.log.add("job", f"Фонове завдання {jid}: {rec['command'][:160]}", "running", job=jid)

        def worker():
            args, use_shell = build_command(command, shell)
            env = os.environ.copy(); env.setdefault("PYTHONIOENCODING", "utf-8"); env.setdefault("PYTHONUTF8", "1")
            try:
                storage.folder(self.paths.jobs_dir)
                with open(rec["out"], "xb") as of, open(rec["err"], "xb") as ef:
                    proc = subprocess.Popen(args, shell=use_shell, stdin=subprocess.DEVNULL, stdout=of, stderr=ef, cwd=cwd or None, env=env,
                                            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, start_new_session=not IS_WIN)
                    rec["pid"] = proc.pid
                    try:
                        proc.wait(timeout=timeout if timeout and timeout > 0 else None)
                    except subprocess.TimeoutExpired:
                        rec["timed_out"] = True
                        kill_tree(proc.pid)
                        proc.wait(timeout=10)
                    rec["returncode"] = proc.returncode
            except Exception as e:
                with open(rec["err"], "ab") as ef:
                    ef.write(f"\n[hub] {e}".encode("utf-8"))
                rec["returncode"] = -1
            rec["duration"] = round(time.time() - rec["t0"], 2)
            rec["state"] = "killed" if rec.get("_killed") else ("timeout" if rec["timed_out"] else ("done" if rec["returncode"] == 0 else "failed"))
            self.log.add("job", f"Завдання {jid} завершено: {rec['state']} (код {rec['returncode']}, {rec['duration']} с)", "ok" if rec["state"] == "done" else "warn", job=jid)

        threading.Thread(target=worker, daemon=True).start()
        return rec

    def _tail(self, path, n_bytes):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - n_bytes))
                return _oem_decode(f.read()), size
        except FileNotFoundError:
            return "", 0

    def get(self, jid, tail=20000):
        rec = self.items.get(jid)
        if not rec:
            return None
        out, osz = self._tail(rec["out"], tail)
        err, esz = self._tail(rec["err"], tail)
        pub = {k: v for k, v in rec.items() if k not in ("out", "err", "t0") and not k.startswith("_")}
        pub.update({"stdout": out, "stderr": err, "stdout_bytes": osz, "stderr_bytes": esz, "elapsed": round(time.time() - rec["t0"], 1),
                    "stdout_file": {"category": "workspace1", "filepath": f"logs/jobs/{jid}.out"}, "stderr_file": {"category": "workspace1", "filepath": f"logs/jobs/{jid}.err"}})
        return pub

    def list(self):
        return [{k: v for k, v in r.items() if k not in ("out", "err", "t0") and not k.startswith("_")} for r in sorted(self.items.values(), key=lambda r: r["t0"], reverse=True)]

    def kill(self, jid):
        rec = self.items.get(jid)
        if not rec or rec["state"] != "running" or not rec.get("pid"):
            return False
        rec["_killed"] = True
        kill_tree(rec["pid"])
        return True

    def cleanup(self, max_age=2 * 86400):
        with self._lock:
            active = {key for key, job in self.items.items() if job["state"] == "running"}
        storage.prune(self.paths.jobs_dir, storage.JOB_FILES, ttl=max_age, active=active)
        storage.prune(self.paths.output_dir, storage.CMD_FILES)


# ─────────────────────────────────────────────────────────────────────────────
#  System helpers
# ─────────────────────────────────────────────────────────────────────────────
def human_size(n):
    n = float(n or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ТБ"


def memory_info():
    if not IS_WIN:
        try:
            with open("/proc/meminfo") as f:
                d = {ln.split(":")[0]: int(ln.split()[1]) * 1024 for ln in f if ":" in ln}
            return {"total": d.get("MemTotal", 0), "free": d.get("MemAvailable", 0)}
        except Exception:
            return {}

    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    ms = MS(); ms.dwLength = ctypes.sizeof(MS)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
    return {"total": ms.ullTotalPhys, "free": ms.ullAvailPhys, "load": ms.dwMemoryLoad}


def system_info(folders: Folders):
    disks = {}
    for cid, p in folders.mapping.items():
        try:
            u = shutil.disk_usage(p)
            disks[os.path.splitdrive(p)[0] or p] = {"total": u.total, "free": u.free}
        except Exception:
            pass
    screen = None
    if IS_WIN:
        try:
            u = ctypes.windll.user32
            u.SetProcessDPIAware()
            screen = {"width": u.GetSystemMetrics(0), "height": u.GetSystemMetrics(1), "virtual": [u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78), u.GetSystemMetrics(79)]}
        except Exception:
            pass
    boot = None
    if IS_WIN:
        try:
            boot = int(ctypes.windll.kernel32.GetTickCount64() // 1000)
        except Exception:
            pass
    return {"hub_version": VERSION, "pid": os.getpid(), "python": sys.version.split()[0], "executable": sys.executable, "os": platform.platform(),
            "machine": platform.machine(), "cpu_count": os.cpu_count(), "memory": memory_info(), "disks": disks, "screen": screen,
            "uptime_seconds": boot, "user": os.environ.get("USERNAME") or os.environ.get("USER"), "hostname": platform.node(),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "cwd": os.getcwd()}


_PROC_CACHE = {}
_PROC_TTL = 4.0                     # 4.22.1: tasklist — зовнішній процес, тож список кешуємо на кілька секунд
_CMD_CACHE = {}
_CMD_TTL = 20.0


def _tasklist_rows(detail=False):
    """Сирий список процесів (кешується).

    4.22.1: `tasklist /V` (з заголовками вікон) на цій машині йде 13–16 с, а звичайний
    `tasklist` — 0,7 с. Тому за замовчуванням беремо швидкий варіант (pid, імʼя, памʼять),
    а заголовки вікон/статус/користувача — лише на явний запит detail=true.
    """
    now = time.time()
    key = bool(detail)
    hit = _PROC_CACHE.get(key)
    if hit and now - hit[0] < _PROC_TTL:
        return hit[1]
    if not IS_WIN:
        out = subprocess.run(["ps", "-eo", "pid,comm,rss"], capture_output=True, text=True).stdout.splitlines()[1:]
        rows = [{"pid": int(x.split()[0]), "name": x.split()[1], "memory": int(x.split()[2]) * 1024} for x in out if x.split()]
    else:
        import csv, io
        args = ["tasklist", "/FO", "CSV", "/NH"] + (["/V"] if detail else [])
        res = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=60)
        rows = []
        for r in csv.reader(io.StringIO(_oem_decode(res.stdout))):
            if detail:
                if len(r) < 9:
                    continue
                mem_col, status, user, title = r[4], r[5], r[6], r[8]
            else:
                if len(r) < 5:
                    continue
                mem_col, status, user, title = r[4], "", "", ""
            try:
                mem = int(re.sub(r"[^\d]", "", mem_col) or 0) * 1024
            except Exception:
                mem = 0
            try:
                pid = int(r[1])
            except Exception:
                continue
            rows.append({"pid": pid, "name": r[0], "memory": mem, "status": status, "user": user, "title": title})
    _PROC_CACHE[key] = (now, rows)
    return rows


def list_processes(flt="", detail=False):
    """Lightweight process list (pid, name, memory) via tasklist CSV; filtered by substring."""
    rows = _tasklist_rows(detail)
    if flt:
        q = flt.lower()
        rows = [r for r in rows if q in json.dumps(r, ensure_ascii=False).lower()]
    return [dict(r) for r in rows]


def process_cmdlines(pids):
    """Command lines for given pids (Windows, via PowerShell CIM). Кеш на 20 с — CIM-запит повільний."""
    if not IS_WIN or not pids:
        return {}
    now = time.time()
    want = [int(p) for p in pids]
    cached = {p: _CMD_CACHE[p][1] for p in want if p in _CMD_CACHE and now - _CMD_CACHE[p][0] < _CMD_TTL}
    todo = [p for p in want if p not in cached]
    if todo:
        ids = ",".join(str(p) for p in todo)
        script = f"Get-CimInstance Win32_Process -Filter \"ProcessId={ids.replace(',', ' OR ProcessId=')}\" | Select-Object ProcessId,CommandLine,ParentProcessId | ConvertTo-Json -Compress"
        r = run_command(script, "powershell", timeout=30)
        try:
            data = json.loads(r["stdout"] or "[]")
            data = data if isinstance(data, list) else [data]
            for d in data:
                info = {"cmdline": d.get("CommandLine"), "parent": d.get("ParentProcessId")}
                pid = int(d["ProcessId"])
                cached[pid] = info
                _CMD_CACHE[pid] = (now, info)
        except Exception:
            return cached
    return cached



_SOUND_LAST = {}


# Що означає кожен сигнал. Интерфейс бере звідси назви й підказки, щоб користувач
# розумів, чому саме пролунав звук (скарга: «чую звуки і не розумію, навіщо вони»).
SOUNDS = {
    "message":  {"file": "message.wav",  "config": "sound_message",
                 "title": "Нове повідомлення",  "hint": "Агент надіслав відповідь у чат"},
    "question": {"file": "question.wav", "config": "sound_question",
                 "title": "Агент ставить питання", "hint": "Агент чекає вашої відповіді, щоб працювати далі"},
    "approval": {"file": "approval.wav", "config": "sound_approval",
                 "title": "Агент просить дозвіл", "hint": "Команда на ПК потребує вашого підтвердження"},
}


def ensure_sound_files(data_dir=None):
    """Генерує два приємні виразні WAV-сигнали (44.1 кГц, 16-біт PCM) без жодних зовнішніх бібліотек:
    - `approval.wav` — триступеневий висхідний акорд (D5 → G5 → C6 ×2), коли ШІ просить доступ / рішення;
    - `message.wav`  — мʼякий двонотний дзвіночок (E5 → B5), коли ШІ надіслав відповідь у чат."""
    import math
    import struct
    import wave

    base = os.path.join(data_dir or os.path.join(os.getcwd(), "_system", "data"), "sounds")
    os.makedirs(base, exist_ok=True)
    sr = 44100

    def _write_notes(filename, notes, gain=0.34):
        fp = os.path.join(base, filename)
        if os.path.isfile(fp) and os.path.getsize(fp) > 1000:
            return fp
        samples = bytearray()
        for freq, dur in notes:
            n = int(sr * dur)
            for i in range(n):
                if freq <= 0:
                    val = 0.0
                else:
                    t = i / sr
                    attack = min(1.0, i / max(1, int(sr * 0.008)))
                    decay = math.exp(-3.4 * (i / max(1, n)))
                    tone = 0.78 * math.sin(2.0 * math.pi * freq * t) + 0.22 * math.sin(4.0 * math.pi * freq * t)
                    val = gain * attack * decay * tone
                s = max(-32767, min(32767, int(val * 32767)))
                samples += struct.pack("<h", s)
        with wave.open(fp, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(bytes(samples))
        return fp

    return {
        "approval": _write_notes(
            "approval.wav",
            [(587.33, 0.13), (783.99, 0.13), (1046.50, 0.22), (0.0, 0.07), (783.99, 0.11), (1174.66, 0.24)],
            gain=0.40,
        ),
        "message": _write_notes(
            "message.wav",
            [(659.25, 0.14), (987.77, 0.26)],
            gain=0.33,
        ),
        # 5.2.2: три короткі ноти «вгору-вгору-вниз» — читається як запитання і не
        # плутається ні з акордом дозволу, ні з дзвіночком повідомлення.
        "question": _write_notes(
            "question.wav",
            [(880.00, 0.10), (1174.66, 0.10), (880.00, 0.20)],
            gain=0.36,
        ),
    }


def play_sound(kind="message", enabled=True, data_dir=None, force=False):
    """Асинхронне відтворення звукового сповіщення Windows через winsound (не блокує UI і працює навіть при Focus Assist)."""
    if not enabled or not IS_WIN or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    now_t = time.time()
    if not force and now_t - _SOUND_LAST.get(kind, 0) < 1.2:
        return True
    _SOUND_LAST[kind] = now_t
    try:
        files = ensure_sound_files(data_dir)
        wav = files.get(kind if kind in SOUNDS else "message")
        if wav and os.path.isfile(wav):
            import winsound
            winsound.PlaySound(wav, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
    except Exception:
        try:
            import winsound
            winsound.MessageBeep({"approval": winsound.MB_ICONEXCLAMATION,
                                  "question": winsound.MB_ICONQUESTION}.get(kind, winsound.MB_OK))
            return True
        except Exception:
            pass
    return False


_TRAY_NOTIFIER = None
_LAST_NOTIFY = {}


def set_tray_notifier(fn):
    global _TRAY_NOTIFIER
    _TRAY_NOTIFIER = fn


def notify(title, text, enabled=True):
    """Сповіщення Windows (4.12): спершу легке системне повідомлення через QSystemTrayIcon,
    резерв — XML-екранований Toast без інʼєкцій лапок та із захистом від спаму."""
    if not enabled or not IS_WIN:
        return False
    clean_t = " ".join(str(title or APP_NAME).split())[:80]
    clean_x = " ".join(str(text or "").split())[:220]
    sig = f"{clean_t}|{clean_x}"
    now_t = time.time()
    if now_t - _LAST_NOTIFY.get(sig, 0) < 4.0:
        return True
    _LAST_NOTIFY[sig] = now_t
    if callable(_TRAY_NOTIFIER):
        try:
            _TRAY_NOTIFIER(clean_t, clean_x)
            return True
        except Exception:
            return False
    return False

def recycle(path):
    """Нативне переміщення файлу або папки у Кошик Windows через Win32 SHFileOperationW (4.12)."""
    target = os.path.abspath(path)
    if not os.path.exists(target):
        return True
    if IS_WIN:
        try:
            import ctypes
            from ctypes import wintypes

            class SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [
                    ("hwnd", wintypes.HWND),
                    ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR),
                    ("fFlags", wintypes.WORD),
                    ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR),
                ]

            op = SHFILEOPSTRUCTW()
            op.hwnd = None
            op.wFunc = 3  # FO_DELETE
            op.pFrom = target + "\0\0"
            op.pTo = None
            op.fFlags = 0x0040 | 0x0010 | 0x0004 | 0x0400  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
            rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            if rc == 0 and not os.path.exists(target):
                return True
            return False          # 6.3: кошик не спрацював — НЕ видаляємо назавжди
        except Exception:
            return False
    try:
        if os.path.isdir(target):
            shutil.rmtree(target)
        else:
            os.remove(target)
    except Exception:
        return False
    return not os.path.exists(target)


def screenshot_png(region=None, scale=1.0, fmt="PNG", quality=85):
    """Return image bytes of the whole virtual screen (or region x,y,w,h)."""
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    if region:
        x, y, w, h = region
        img = img.crop((x, y, x + w, y + h))
    if scale and 0 < scale < 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
    import io
    buf = io.BytesIO()
    if fmt.upper() in ("JPG", "JPEG"):
        img.convert("RGB").save(buf, "JPEG", quality=int(quality))
    else:
        img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), img.size


def directory_ids(config):
    """Read-only legacy hint for local agents. Never a new room publication target."""
    primary = str(config.get("bin_id") or "").strip()
    return [primary] if primary else []


class Hub:
    """Composition root shared by the API and the window."""

    def __init__(self, workspace_dir=HERE, profile="", port=50165, *, prepared=None):
        if prepared is not None and (prepared.paths.profile != profile or
                getattr(prepared.paths, "install_root", prepared.paths.workspace) != os.path.abspath(workspace_dir)):
            raise ValueError("Prepared appearance must belong to this workspace and profile")
        self.paths = prepared.paths if prepared is not None else Paths(workspace_dir, profile)
        self.port = port
        self.profile = profile
        self.config = prepared if prepared is not None else Config(self.paths)
        self.log = ActionLog(self.paths, int(self.config.get("log_keep_days") or 14))
        self.log.prune()
        for src, dst in self.paths.migrated:
            self.log.add("system", f"Порядок у папці: {os.path.relpath(src, self.paths.workspace)} → {os.path.relpath(dst, self.paths.workspace)}")
        self.folders = Folders(self.config, self.paths)
        self.messages = Messages(self.paths, self.folders, self.log)
        self.agent_bus = AgentBus(self)
        try:
            import hub_runtime.agents.questions as hub_questions
            self.questions = hub_questions.Questions(self.paths, self)
        except Exception as e:                 # the bridge must never take the hub down
            self.log.add("questions", f"Міст питань не запустився: {e}", "error")
            self.questions = None
        # 4.9: реєстр чатів з агентами — кожен чат має власний id, власну історію й власну папку
        try:
            import hub_runtime.services.chats as hub_chats
            self.chats = hub_chats.Chats(self)
            self.messages.attach(self.chats)
        except Exception as e:
            self.log.add("chats", f"Реєстр чатів не запустився: {e}", "error")
            self.chats = None
        self.approvals = Approvals(self.config, self.log)
        self.launch_hooks = LaunchHooks()       # 6.6: явні хуки запуску задачі
        self.jobs = Jobs(self.paths, self.log, int(self.config.get("max_output_bytes") or 400_000))
        self.jobs.cleanup()
        self.tunnel_url = ""
        self.tunnel_state = "off"
        self.started = time.time()
        self.incident = self._check_clean_start()
        self.messages.sync_tasks_file()
        if self.chats is not None:
            try:
                self.chats.auto_clean()
            except Exception as e:
                self.log.add("chats", f"Автоприбирання чатів не виконано: {e}", "warn")
        self.team = None                  # 5.0: стару «Команду» 4.x замінено на hub_crew (див. нижче)
        # 5.0: черга виконання команд — агенти не запускають одне й те саме і не перевантажують ПК
        import hub_runtime.services.job_queue as hub_exec
        self.exec_gate = hub_exec.ExecGate(max_parallel=int(self.config.get("exec_parallel") or 3),
                                           cpu_limit=int(self.config.get("exec_cpu_limit") or 92), log=self.log, memory=memory_info)
        # 5.0: міст до розширення Chrome (вкладки arena.ai, черга, завантаження файлів, здоровʼя чатів)
        try:
            if self.paths.public_install:
                from hub_optional_runtime import DisabledBridge
                self.bridge = DisabledBridge(self.port)
            else:
                import hub_runtime.agents.browser_bridge as hub_bridge
                self.bridge = hub_bridge.Bridge(self)
        except Exception as e:
            self.log.add("bridge", f"Міст розширення не запустився: {e}", "error")
            self.bridge = None
        try:
            import hub_runtime.agents.models as hub_llm                    # 5.2: моделі ШІ через акаунти в браузері + тест зору
            self.llm = hub_llm.LLM(self)
        except Exception as e:
            self.log.add("llm", f"Модуль моделей не запустився: {e}", "error")
            self.llm = None
        try:
            if self.paths.public_install:
                self.crew = None
            else:
                import hub_runtime.agents.team as hub_crew
                self.crew = hub_crew.Crew(self)
        except Exception as e:           # the team module must never take the hub down
            self.log.add("crew", f"Модуль команди не запустився: {e}", "error")
            self.crew = None

    # ── 4.4: clean/unclean shutdown marker ───────────────────────────────────
    def public_url(self):
        """Публічна адреса хаба (тунель), якщо вона вже є."""
        return (getattr(self, "tunnel_url", "") or "").strip()

    @property
    def _run_marker(self):
        return os.path.join(self.paths.data, f"running{('_' + self.profile) if self.profile else ''}.json")

    def _check_clean_start(self):
        """If the previous instance did not remove its marker, it crashed or was killed — agents must re-verify their last steps."""
        incident = None
        try:
            if os.path.exists(self._run_marker):
                with open(self._run_marker, "r", encoding="utf-8") as f:
                    prev = json.load(f)
                incident = {"type": "unclean_shutdown", "previous_start": prev.get("started"), "previous_pid": prev.get("pid"),
                            "detected": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "text": "Попередній запуск AI Sync Hub завершився аварійно (процес зупинили або ПК вимкнувся). "
                                    "Перед продовженням перевірте стан своїх останніх дій на диску."}
                self.log.add("system", f"Аварійне завершення попереднього запуску (з {prev.get('started')}, pid {prev.get('pid')})", "warn")
            with open(self._run_marker, "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "started": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "version": VERSION}, f)
        except Exception as e:
            self.log.add("system", f"Маркер запуску: {e}", "warn")
        return incident

    def write_ext_config(self):
        """4.8: покласти адресу й ключ у папку розширення — йому більше не треба нічого вписувати руками.

        4.22.1: паралельний тестовий профіль (`--profile …`) більше НЕ перезаписує config.json
        розширення — інакше другорядна копія «відбирала» у головного хаба звʼязок із Chrome.
        """
        if getattr(self.paths, "public_install", False):
            return ""  # no browser extension config unless its adapter exists
        if self.profile:
            return ""
        try:
            os.makedirs(self.paths.ext_dir, exist_ok=True)
            # 6.6: ключ БІЛЬШЕ НЕ лежить у config.json. Папка розширення — це файли
            # проєкту: її копіюють, архівують, бекаплять. Ключ у ній = ключ до всього API.
            # Пишемо лише адресу; ключ розширення забирає з chrome.storage.local
            # (його заповнює первинна установка через config.json зі старих версій).
            data = {"hub_url": f"http://127.0.0.1:{self.port}",
                    "key_hint": "ключ видалено з цього файлу (6.6) — він зберігається у chrome.storage.local",
                    "port": self.port, "hub_version": VERSION, "written": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
            path = os.path.join(self.paths.ext_dir, "config.json")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            return path
        except Exception as e:
            try:
                self.log.add("system", f"Не вдалося записати arena_bridge_ext/config.json: {e}", "warn")
            except Exception:
                pass
            return ""

    def clear_incident(self):
        self.incident = None

    def shutdown(self, reason="вихід"):
        """Graceful stop: kill what agents started, then drop the marker so the next start is «clean»."""
        rooms = getattr(self, "rooms", None)
        if getattr(rooms, "startup", None) is not None:
            rooms.startup.stop(closing=True)
        elif getattr(rooms, "channel", None) is not None:
            rooms.channel.close()
        try:
            if getattr(self, "chats", None) is not None:
                self.chats.stop()
        except Exception:
            pass
        try:
            if getattr(self, "crew", None) is not None:
                self.crew.stop()
        except Exception:
            pass
        try:
            self.jobs.kill_all(reason)
        except Exception:
            pass
        try:
            if os.path.exists(self._run_marker):
                os.remove(self._run_marker)
        except Exception:
            pass

    def safety(self, key):
        cfg = self.config.get("safety") or {}
        try:
            return type(SAFETY_LIMITS[key])(cfg.get(key, SAFETY_LIMITS[key]))
        except Exception:
            return SAFETY_LIMITS[key]

    def free_gb(self, path):
        try:
            return shutil.disk_usage(path).free / 1e9
        except Exception:
            return None

    @property
    def accepting(self):
        return True   # 6.5: вимикач «Доступ агентів» прибрано — доступ керується правами кожного чату

    def set_accepting(self, on):
        self.config.set("accepting_connections", bool(on))
        self.log.add("system", "Доступ агента увімкнено" if on else "Доступ агента призупинено", "ok" if on else "warn")
        if not on and self.config.get("stop_jobs_on_pause", True):
            try:
                n = self.jobs.kill_all("доступ вимкнено")
                self.approvals_clear()
                if n:
                    self.log.add("system", f"Разом із доступом зупинено {n} фонових процесів агентів", "warn")
            except Exception:
                pass

    def approvals_clear(self):
        try:
            for rec in self.approvals.pending():
                self.approvals.decide(rec["id"], False, by="система (доступ вимкнено)")
        except Exception:
            pass

    def check_key(self, key):
        want = self.config.get("access_key") or ""
        if not key:
            return False
        if want and secrets.compare_digest(str(key), want):
            return True
        # Сумісність після ротації обмежена 7 днями; старі ключі не повинні залишатися чинними назавжди.
        now = datetime.now()
        for h in (self.config.get("key_history") or []):
            h = h or {}
            old = h.get("key") or ""
            retired = h.get("retired") or ""
            if not old or not retired or not secrets.compare_digest(str(key), old):
                continue
            try:
                age = (now - datetime.strptime(retired, "%Y-%m-%d %H:%M:%S")).total_seconds()
            except (TypeError, ValueError):
                continue
            if 0 <= age <= 7 * 86400:
                return True
        return False


class AgentBus:
    """4.17: Внутрішня шина прямого обміну повідомленнями та даними між ШІ-агентами різних чатів і ролей."""

    def __init__(self, hub):
        self.hub = hub
        self.lock = threading.RLock()
        sfx = f".{hub.profile}" if getattr(hub, "profile", "") else ""
        self.path = os.path.join(hub.paths.agent_data, f"agent_bus{sfx}.json")
        self._items = []
        self._seq = 0
        self._load()

    def _load(self):
        try:
            if os.path.isfile(self.path):
                d = json.load(open(self.path, encoding="utf-8"))
                self._items = list(d.get("items") or [])
                self._seq = int(d.get("seq") or len(self._items))
        except Exception:
            self._items = []

    def _save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"seq": self._seq, "items": self._items[-300:]}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def post(self, sender: str, to: str, text: str, sender_name: str = "", kind: str = "message", payload=None):
        with self.lock:
            self._seq += 1
            item = {
                "id": self._seq,
                "from": str(sender or "").strip(),
                "from_name": str(sender_name or sender or "ШІ-агент").strip(),
                "to": str(to or "*").strip(),
                "kind": str(kind or "message").strip(),
                "text": str(text or ""),
                "payload": payload if isinstance(payload, dict) else {},
                "ts": time.time(),
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "read_by": [],
            }
            self._items.append(item)
            self._items = self._items[-300:]
            self._save()
            return dict(item)

    def fetch(self, target: str, unread_only: bool = True, mark_read: bool = True):
        key = str(target or "").strip()
        out = []
        changed = False
        with self.lock:
            for it in self._items:
                dest = it.get("to") or "*"
                if dest not in ("*", key) and key:
                    continue
                if it.get("from") == key and dest != key:
                    continue
                already = key in (it.get("read_by") or [])
                if unread_only and already:
                    continue
                out.append(dict(it))
                if mark_read and key and not already:
                    it.setdefault("read_by", []).append(key)
                    changed = True
            if changed:
                self._save()
        return out
