# -*- coding: utf-8 -*-
"""Експерти WorkBuddy: справжній маркетплейс і повні інструкції.

WorkBuddy бере експертів із публічного COS-маркетплейсу:
`https://acc-1258344699.cos.accelerate.myqcloud.com/workbuddy/expert-marketplace`
  * `expert_center.json` — маніфест (429 експертів, 15 категорій);
  * `/plugins/<bundle>/agents/<agent>.md` — **повний** текст інструкцій експерта
    (YAML-frontmatter + роль, здібності, тригери скілів, правила);
  * `/bundles/<bundle>.tar.gz` — повний пакет (скіли, довідники, MCP) — Hub його не тягне,
    але персонаж і скіли беруться з маркетплейсу.

Кеш: `_system/data/wbexperts/` (manifest.json + personas/*.md + avatars/*.png).
Мережа — лише коли файлу немає в кеші; усе інше читається з диска.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://acc-1258344699.cos.accelerate.myqcloud.com/workbuddy/expert-marketplace"
MANIFEST = "/expert_center.json"
TTL = 12 * 3600
_cache_root = None
_lock = threading.RLock()
_memo = {"manifest": None, "at": 0.0}
_personas = {}
_NAME_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
_SAFE_RX = re.compile(r"^/[A-Za-z0-9][A-Za-z0-9_./-]{0,180}$")


class ExpertError(Exception):
    pass


def root(base=None):
    """Тека кешу експертів (поряд із даними Hub)."""
    global _cache_root
    if _cache_root is not None:
        return _cache_root
    if base is not None:
        _cache_root = Path(base) / "wbexperts"
    else:
        _cache_root = Path(__file__).resolve().parent.parent / "data" / "wbexperts"
    _cache_root.mkdir(parents=True, exist_ok=True)
    return _cache_root


def _get(path, timeout=30, limit=8_000_000):
    url = BASE + path
    req = urllib.request.Request(url, headers={"User-Agent": "AI Sync Hub (WorkBuddy expert bridge)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ExpertError("Файл завеликий")
    return data


def _loc(v):
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return str(v.get("en") or v.get("zh") or "")
    return ""


def manifest(refresh=False):
    """Маніфест маркетплейсу: {experts, categories}. З кешем на диску."""
    with _lock:
        if not refresh and _memo["manifest"] and time.time() - _memo["at"] < TTL:
            return _memo["manifest"]
    cache = root() / "manifest.json"
    data = None
    if not refresh and cache.is_file() and time.time() - cache.stat().st_mtime < TTL:
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    if data is None:
        try:
            raw = _get(MANIFEST, timeout=40, limit=24_000_000)
            data = json.loads(raw.decode("utf-8", "replace"))
            try:
                cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
        except (ExpertError, OSError, ValueError, urllib.error.URLError) as e:
            if cache.is_file():                 # мережа впала — беремо старий кеш
                try:
                    data = json.loads(cache.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    data = None
            if data is None:
                raise ExpertError("Маркетплейс експертів недоступний: %s" % e)
    if not isinstance(data, dict):
        raise ExpertError("Некоректний маніфест експертів")
    with _lock:
        _memo.update({"manifest": data, "at": time.time()})
    return data


def items(refresh=False):
    """Нормалізований список експертів (id, ім'я, професія, тип, учасники команди)."""
    data = manifest(refresh)
    out = []
    for e in data.get("experts") or []:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        members = []
        for m in (e.get("members") or [])[:12]:
            if isinstance(m, dict) and isinstance(m.get("id"), str):
                members.append({"id": m["id"], "name": _loc(m.get("displayName")), "profession": _loc(m.get("profession")),
                                "role": m.get("role") or "", "prompt": _loc(m.get("defaultInitPrompt")),
                                "prompt_file": m.get("promptFile") or ""})
        tags = [_loc(t) for t in (e.get("tags") or [])[:6]]
        out.append({
            "id": e["id"], "category": e.get("categoryId") or "", "name": _loc(e.get("displayName")),
            "profession": _loc(e.get("profession")), "description": _loc(e.get("description")),
            "avatar": e.get("avatar") or "", "type": e.get("expertType") or "agent",
            "plugin": e.get("plugin") or "", "agent": e.get("agentName") or "",
            "prompt_file": e.get("promptFile") or "", "tags": [t for t in tags if t],
            "init_prompt": _loc(e.get("defaultInitPrompt")), "members": members,
            "quick": [_loc(q) for q in (e.get("quickPrompts") or [])[:4]],
        })
    return out


def categories(refresh=False):
    data = manifest(refresh)
    out = []
    for c in data.get("categories") or []:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            out.append({"id": c["id"], "name": _loc(c.get("name")) or c["id"]})
    return out


def _strip_front(text):
    return re.sub(r"^---\s*\n.*?\n---\s*\n", "", text or "", count=1, flags=re.S).strip()


def persona(path, refresh=False):
    """Повний markdown інструкцій експерта з маркетплейсу (кеш на диску)."""
    if not isinstance(path, str) or not _SAFE_RX.match(path) or ".." in path:
        raise ExpertError("Некоректний шлях інструкцій")
    key = path.strip("/").replace("/", "_")
    cache = root() / "personas" / key
    with _lock:
        if not refresh and key in _personas:
            return _personas[key]
    if not refresh and cache.is_file():
        try:
            text = cache.read_text(encoding="utf-8", errors="replace")
            with _lock:
                _personas[key] = text
            return text
        except OSError:
            pass
    raw = _get(path, timeout=30, limit=400_000)
    text = _strip_front(raw.decode("utf-8", "replace"))[:20000]
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(text, encoding="utf-8")
    except OSError:
        pass
    with _lock:
        _personas[key] = text
    return text


def expert(id_, refresh=False):
    """Один експерт + повні інструкції (з кешу або з маркетплейсу)."""
    if not isinstance(id_, str) or not _NAME_RX.match(id_):
        return None
    e = next((x for x in items(refresh) if x["id"] == id_), None)
    if not e:
        return None
    out = dict(e)
    try:
        out["prompt"] = persona(e["prompt_file"], refresh) if e.get("prompt_file") else ""
    except ExpertError as ex:
        out["prompt"] = ""
        out["error"] = str(ex)
    if out.get("type") == "team":
        for m in out["members"]:
            try:
                m["prompt"] = persona(m["prompt_file"]) if m.get("prompt_file") else ""
            except ExpertError:
                m["prompt"] = ""
    return out


def avatar(name, refresh=False):
    """Байти аватара експерта (кеш на диску) — щоб UI не залежав від CDN."""
    if not isinstance(name, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}\.png$", name):
        raise ExpertError("Некоректний аватар")
    cache = root() / "avatars" / name
    if not refresh and cache.is_file():
        try:
            return cache.read_bytes()
        except OSError:
            pass
    raw = _get("/avatars/" + name, timeout=25, limit=2_000_000)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(raw)
    except OSError:
        pass
    return raw


def persona_for_cli(expert_id):
    """Текст ролі для промпту: кореневий експерт + (для команди) учасники."""
    e = expert(expert_id)
    if not e or not e.get("prompt"):
        return ""
    head = "Ти — експерт WorkBuddy «%s» (%s). Нижче — твої повні інструкції, дотримуйся їх:\n\n" % (
        e.get("profession") or e.get("name") or expert_id, e.get("name") or "")
    parts = [head + e["prompt"]]
    if e.get("type") == "team":
        for m in e.get("members") or []:
            if m.get("prompt"):
                parts.append("Учасник команди «%s» (%s), роль: %s\n\n%s" % (
                    m.get("profession") or m.get("name"), m.get("name"), m.get("role") or "member", m["prompt"]))
    return "\n\n---\n\n".join(parts)[:60000]
