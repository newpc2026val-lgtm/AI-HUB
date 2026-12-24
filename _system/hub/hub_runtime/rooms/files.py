"""Narrow, read-only file grants for locally connected agents.

No shell, directory aliases, writes, global folder registration or arbitrary path API.
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException

MAX_TEXT = 256 * 1024
MAX_ENTRIES = 250
MAX_INSPECTED = 2000
TEXT_TYPES = frozenset("""
    .txt .md .rst .csv .tsv .html .htm .css .scss .less .js .mjs .cjs .ts .tsx
    .jsx .vue .svelte .py .pyw .java .kt .c .cpp .hpp .h .cs .go .rs .rb .swift
    .php .sql .xml .json .yaml .yml .toml .lua .sh .ps1 .dart .r .tex .srt
""".split())
PRIVATE = re.compile(r"(?:^|[._ -])(?:env|secrets?|passwords?|passwd|tokens?|api[_ -]?keys?|keys?|"
                     r"credentials?|private|cookies?|sessions?|auth|config|tunnel[_ -]?config|"
                     r"id_(?:rsa|ed25519|ecdsa)|паро(?:ль|лі)|ключі?)(?:$|[._ -])", re.I)
DENIED = {"_system", "agents", "_updates", "chats", "received_files", "ai_sync_hub_agent.md", "node_modules",
          "__pycache__", "venv", "appdata", "windows", "programdata", "program files",
          "program files (x86)", "system volume information", "local storage", "login data"}
ALIAS = re.compile(r"~\d+(?:\.|$)")
BAD_CHARS = re.compile(r'[\x00-\x1f<>:"\\|?*]')
SECRET_TEXT = re.compile(r"-----BEGIN [^\r\n]*PRIVATE KEY-----|"
                         r"""(?i:\b(?:password|passwd|secret|access[_-]?key|api[_-]?key|private[_-]?key|"""
                         r"""access[_-]?token|client[_-]?secret)\b["']?\s*[:=]\s*["']?[^\s"']{6,})""")
PRIVATE_ATTRS = (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN |
                 stat.FILE_ATTRIBUTE_SYSTEM | stat.FILE_ATTRIBUTE_OFFLINE | stat.FILE_ATTRIBUTE_DEVICE)


def _deny():
    raise HTTPException(403, "Оберіть окрему локальну папку проєкту без системних файлів та посилань.")


def _name_ok(name):
    return (name and len(name) <= 240 and not name.startswith(".") and not name.endswith((" ", "."))
            and not BAD_CHARS.search(name) and not ALIAS.search(name)
            and name.casefold() not in DENIED and not PRIVATE.search(name)
            and not getattr(os.path, "isreserved", lambda n: False)(name))


def _stat(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & PRIVATE_ATTRS:
        _deny()
    if not stat.S_ISDIR(info.st_mode):
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.suffix.casefold() not in TEXT_TYPES:
            _deny()
    return info


def _within(path, parent):
    return path == parent or parent in path.parents


def _check_root(path, hub):
    home = Path.home()
    if not path.is_absolute() or path == Path(path.anchor) or len(path.parts) < 3:
        _deny()
    if os.name == "nt" and not re.fullmatch(r"[a-zA-Z]:", path.drive):
        _deny()
    if path in (home, home.parent, *(home / n for n in
                ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "OneDrive"))):
        _deny()
    if path.name.casefold() in {"users", "desktop", "documents", "downloads", "onedrive"}:
        _deny()
    # Reject parent aliases, reparse points and private components. The system temp
    # directory itself can have hidden ancestors; validate user-selected descendants.
    for part in (path, *path.parents):
        if not part.name:
            continue
        attrs = part.lstat()
        if stat.S_ISLNK(attrs.st_mode) or getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            _deny()
        if not _name_ok(part.name):
            if (part.name.casefold() == "appdata" and _within(path, part / "Local" / "Temp")
                    and path != part / "Local" / "Temp"):
                continue
            _deny()
    if path.resolve(strict=True) != path:
        _deny()
    # A grant is independent from the hub's global workspace aliases and may
    # never overlap a hidden grant or an application-managed data directory.
    private = [Path(hub.paths.system), Path(hub.paths.chats_root), Path(hub.paths.received)]
    if getattr(hub.paths, "agents", None):
        private.append(Path(hub.paths.agents))
    private.extend(Path(p) for key, p in hub.folders.mapping.items() if p and hub.folders.role(key) == "hidden")
    for p in private:
        if _within(path, p) or _within(p, path):
            _deny()
    if (path / "_system" / "hub" / "hub_core.py").exists():
        _deny()
    info = _stat(path)
    if not stat.S_ISDIR(info.st_mode) or not info.st_ino:
        _deny()
    return info.st_dev, info.st_ino


def _file_data(path, original):
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if (not os.path.samestat(info, original) or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or not os.path.samestat(_stat(path), info)):
            _deny()
        if info.st_size > MAX_TEXT:
            raise HTTPException(413, "Файл більший за 256 КіБ.")
        data = stream.read(MAX_TEXT + 1)
        if len(data) > MAX_TEXT:
            raise HTTPException(413, "Файл більший за 256 КіБ.")
    if b"\0" in data:
        _deny()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(415, "Доступні лише текстові файли UTF-8.") from None
    if SECRET_TEXT.search(text):
        _deny()
    return {"text": text}


@dataclass(frozen=True)
class Folder:
    root: Path
    identity: tuple

    @classmethod
    def grant(cls, raw, hub):
        try:
            path = Path(raw)
            return cls(path, _check_root(path, hub))
        except (OSError, ValueError, RuntimeError):
            _deny()

    def verify(self, hub):
        try:
            if _check_root(self.root, hub) != self.identity:
                _deny()
        except (OSError, ValueError, RuntimeError):
            _deny()

    def _resolve(self, raw):
        if not isinstance(raw, str) or len(raw) > 1024:
            _deny()
        parts = raw.split("/") if raw else []
        if len(parts) > 32:
            _deny()
        path = self.root
        info = _stat(path)
        for name in parts:
            if not _name_ok(name):
                _deny()
            path = path / name
            info = _stat(path)
        if not _within(path.resolve(strict=True), self.root) or path.resolve(strict=True) != path:
            _deny()
        return path, info

    def access(self, action, relative, hub):
        try:
            self.verify(hub)
            path, info = self._resolve(relative)
            if action == "list" and stat.S_ISDIR(info.st_mode):
                rows, truncated = [], False
                with os.scandir(path) as scan:
                    for index, ent in enumerate(scan):
                        if len(rows) >= MAX_ENTRIES or index >= MAX_INSPECTED:
                            truncated = True
                            break
                        if not _name_ok(ent.name):
                            continue
                        try:
                            child = _stat(path / ent.name)
                        except (OSError, ValueError, HTTPException):
                            continue
                        is_folder = stat.S_ISDIR(child.st_mode)
                        if not is_folder and child.st_size > MAX_TEXT:
                            continue
                        rows.append({"name": ent.name, "kind": "folder" if is_folder else "file"})
                result = {"entries": sorted(rows, key=lambda item: item["name"].casefold()), "truncated": truncated}
            elif action == "read" and stat.S_ISREG(info.st_mode):
                result = _file_data(path, info)
            else:
                _deny()
            self.verify(hub)
            if not os.path.samestat(self._resolve(relative)[1], info):
                _deny()
            return result
        except (OSError, ValueError, RuntimeError):
            _deny()
