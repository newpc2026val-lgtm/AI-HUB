"""Міст WorkBuddy → AI Sync Hub (лише читання).

Читає локальну теку даних WorkBuddy (%USERPROFILE%\\.workbuddy-ai), не
запускаючи WorkBuddy: перелік моделей, каталог хмарних моделей, локальні
чати, скіли та денний бонус. Нічого не записує назад, не використовує
обліковий сеанс WorkBuddy і не звертається до його хмарних адрес.

Уся робота з диском — лише читання. Базу даних відкриваємо в режимі
`mode=ro`; якщо жива WAL-база зайнята, працюємо з тимчасовою копією.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import time
import urllib.parse
from pathlib import Path
from starlette.requests import Request

MAX_JSON = 2_000_000
MAX_SNAPSHOT = 12_000_000
MAX_TRANSCRIPT = 16_000_000
MAX_MESSAGES = 300
MAX_TEXT = 4000
MAX_PREVIEW = 180

_SID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_REMINDER = re.compile(r"<system-reminder[\s\S]*?</system-reminder>")
_QUERY_TAG = re.compile(r"</?user_query>")
_FREE = re.compile(r"^x?0+(?:\.0+)?(?:\s*credits?)?$", re.IGNORECASE)


# ── розташування і читання ──────────────────────────────────────────────────

def data_dir():
    """Тека даних WorkBuddy або None. HUB_WB_DIR — лише для перевірок."""
    import wb_cli
    if wb_cli.public_host():
        return None
    override = os.environ.get("HUB_WB_DIR", "").strip()
    base = Path(override) if override else Path.home() / ".workbuddy-ai"
    try:
        if not base.is_absolute() or base.is_symlink() or not base.is_dir():
            return None
    except OSError:
        return None
    return base


def _read_json(path, limit=MAX_JSON):
    try:
        path = Path(path)
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as fh:
            raw = fh.read(limit + 1)
        if len(raw) > limit:
            return None
        return json.loads(raw.decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None


def _connect(base):
    """(connection, tmpdir). Лише читання; копія — тільки як запасний шлях."""
    src = base / "workbuddy.db"
    try:
        if src.is_symlink() or not src.is_file():
            return None, None
    except OSError:
        return None, None
    try:
        con = sqlite3.connect(src.as_uri() + "?mode=ro", uri=True, timeout=1.5)
        con.row_factory = sqlite3.Row
        con.execute("select 1 from sessions limit 1").fetchone()
        return con, None
    except sqlite3.Error:
        pass
    tmp = tempfile.mkdtemp(prefix="wb-bridge-")
    try:
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(src) + suffix)
            if p.is_file() and not p.is_symlink():
                shutil.copyfile(p, Path(tmp) / ("wb.db" + suffix))
        con = sqlite3.connect(str(Path(tmp) / "wb.db"))
        con.row_factory = sqlite3.Row
        con.execute("select 1 from sessions limit 1").fetchone()
        return con, tmp
    except (OSError, sqlite3.Error):
        shutil.rmtree(tmp, ignore_errors=True)
        return None, None


def _close(con, tmp):
    try:
        if con is not None:
            con.close()
    except sqlite3.Error:
        pass
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


# ── текст повідомлень ───────────────────────────────────────────────────────

def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") in ("input_text", "output_text", "text") and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return ""


def _clean(text, limit=MAX_TEXT):
    text = _REMINDER.sub("", text or "")
    text = _QUERY_TAG.sub("", text).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


_CHECK_HINTS = ("pytest", "check_", "--check", "tests/", "tests\\", "npm test", "node --test", "node --check",
                "py_compile", "compileall", "ruff", "mypy", "eslint", "lint", "verify", "unittest")


def _tool_title(name, args):
    """Людський заголовок кроку інструмента, як у стрічці WorkBuddy: (title, detail, file)."""
    a = args if isinstance(args, dict) else {}
    path = a.get("file_path") or a.get("path") or a.get("image_path") or a.get("notebook_path") or ""
    base = os.path.basename(str(path).replace("\\", "/")) if path else ""
    n = (name or "").lower()
    if n in ("viewimage", "view_image", "read_image"):
        return "Viewed image", base, base
    if n in ("read", "readfile", "read_file"):
        if base.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")):
            return "Viewed image", base, base
        return "View files", base, base
    if n in ("edit", "write", "multiedit", "multi_edit", "str_replace", "str_replace_editor", "apply_patch", "create_file", "notebookedit"):
        return "Modify", base, base
    if n in ("bash", "powershell", "shell", "run_command", "terminal", "exec"):
        cmd = str(a.get("command") or "")
        if any(k in cmd.lower() for k in _CHECK_HINTS):
            return "Run checks", cmd, base
        return "Run command", cmd, base
    if n in ("glob", "grep", "search", "ls", "list_dir", "find", "ripgrep"):
        return "Search files", base or str(a.get("pattern") or ""), base
    if n == "present_files":
        return "Presented files", "", ""
    if n in ("webfetch", "web_fetch", "websearch", "web_search"):
        return "Web search", str(a.get("query") or a.get("url") or ""), ""
    if n in ("todowrite", "todo_write", "taskcreate", "taskupdate", "task_create", "task_update"):
        return "Updated the plan", "", ""
    return (name or "Tool"), "", base


def _transcripts(base):
    """{session_id: шлях до .jsonl} для всіх тек проєктів."""
    out = {}
    projects = base / "projects"
    try:
        if not projects.is_dir() or projects.is_symlink():
            return out
        for folder in projects.iterdir():
            try:
                if folder.is_symlink() or not folder.is_dir():
                    continue
                for f in folder.iterdir():
                    if f.is_file() and not f.is_symlink() and f.suffix.lower() == ".jsonl":
                        out.setdefault(f.stem, f)
            except OSError:
                continue
    except OSError:
        pass
    return out


def _preview(path):
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > 96 * 1024:
                fh.seek(size - 96 * 1024)
            data = fh.read(96 * 1024).decode("utf-8", "replace")
    except OSError:
        return ""
    for line in reversed(data.splitlines()):
        if "message" not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("type") != "message":
            continue
        text = _clean(_text_of(obj.get("content")), MAX_PREVIEW)
        if text:
            return text
    return ""


# ── чати ────────────────────────────────────────────────────────────────────

def _chats_stamp(base):
    """Відбиток стану чатів WorkBuddy: новий чат або повідомлення → інший stamp."""
    con, tmp = _connect(base)
    if con is None:
        return 0
    try:
        row = con.execute("select count(*), max(coalesce(last_activity_at, updated_at, created_at)) from sessions where deleted_at is null or deleted_at in ('', '-1')").fetchone()
        newest = 0
        for p in (Path(base) / "projects").rglob("*.jsonl"):
            try:
                m = p.stat().st_mtime_ns
            except OSError:
                continue
            newest = max(newest, m)
        return int((row[0] or 0)) * 10**18 + int(row[1] or 0) * 1000 + (newest // 10**9 % 1000)
    except sqlite3.Error:
        return 0
    finally:
        _close(con, tmp)


def list_chats(base, query="", limit=80, light=False):
    """Список чатів WorkBuddy. light=True — без читання транскриптів (швидко, для живого оновлення)."""
    if base is None:
        return []
    limit = max(1, min(int(limit or 80), 300))
    con, tmp = _connect(base)
    if con is None:
        return []
    try:
        rows = con.execute(
            """
            select s.id, s.title, s.custom_title, s.model, s.cwd, s.status, s.created_at,
                   s.updated_at, s.last_activity_at, s.source_mode, u.used, u.size,
                   s.space_id, sp.name as space_name
            from sessions s left join session_usage u on u.session_id = s.id
            left join spaces sp on sp.id = s.space_id
            where s.deleted_at is null or s.deleted_at in ('', '-1')
            order by coalesce(s.last_activity_at, s.updated_at, s.created_at) desc
            limit ?
            """, (limit * 3,)).fetchall()
    except sqlite3.Error:
        _close(con, tmp)
        return []
    transcripts = {} if light and not (query or "").strip() else _transcripts(base)
    needle = (query or "").strip().lower()
    out = []
    for r in rows:
        title = r["custom_title"] or r["title"] or ""
        path = transcripts.get(r["id"])
        preview = _preview(path) if (path and not light) else ""
        cwd = r["cwd"] or ""
        if needle and needle not in title.lower() and needle not in cwd.lower() and needle not in preview.lower():
            continue
        try:
            size = path.stat().st_size if path else 0
        except OSError:
            size = 0
        out.append({
            "id": r["id"], "title": title, "model": r["model"] or "", "cwd": cwd,
            "status": r["status"] or "", "mode": r["source_mode"] or "",
            "space_id": r["space_id"] or "", "space": r["space_name"] or "",
            "created_at": r["created_at"], "updated_at": r["updated_at"],
            "last_activity_at": r["last_activity_at"],
            "used": r["used"], "size": r["size"],
            "transcript": bool(path), "bytes": size, "preview": preview,
        })
        if len(out) >= limit:
            break
    _close(con, tmp)
    return out


def read_chat(base, sid, limit=MAX_MESSAGES):
    if base is None or not _SID.match(sid or ""):
        return None
    path = _transcripts(base).get(sid)
    if path is None:
        return None
    messages, tools, total = [], 0, 0
    title, cwd, model = "", "", ""
    truncated = False
    try:
        with path.open("rb") as fh:
            for raw in fh:
                total += len(raw)
                if total > MAX_TRANSCRIPT:
                    truncated = True
                    break
                if b'"type"' not in raw:
                    continue
                try:
                    obj = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                kind = obj.get("type")
                if not model:
                    pd = obj.get("providerData")
                    if isinstance(pd, dict) and isinstance(pd.get("model"), str):
                        model = pd["model"]
                if kind == "ai-title":
                    title = obj.get("aiTitle") or title
                elif kind == "message":
                    role = obj.get("role")
                    if role not in ("user", "assistant"):
                        continue
                    text = _clean(_text_of(obj.get("content")))
                    if not text:
                        continue
                    if len(messages) >= limit:
                        truncated = True
                        continue
                    messages.append({"role": role, "text": text, "ts": obj.get("timestamp")})
                    cwd = cwd or obj.get("cwd") or ""
                elif kind == "function_call":
                    tools += 1
                    if len(messages) >= limit:
                        truncated = True
                        continue
                    args = obj.get("arguments")
                    if isinstance(args, str):
                        try:
                            parsed = json.loads(args)
                        except ValueError:
                            parsed = {}
                    elif isinstance(args, dict):
                        parsed = args
                    else:
                        parsed = {}
                    step, detail, fname = _tool_title(obj.get("name") or "tool", parsed)
                    messages.append({"role": "tool", "name": obj.get("name") or "tool", "title": step,
                                     "file": fname, "text": (detail or "")[:220], "ts": obj.get("timestamp")})
    except OSError:
        return None
    return {"id": sid, "title": title, "cwd": cwd, "model": model, "messages": messages, "tool_calls": tools,
            "truncated": truncated, "bytes": total}


# ── скіли ───────────────────────────────────────────────────────────────────

def _skills_market(base):
    """Маркет скілів WorkBuddy (235 позицій): те, що можна поставити з каталогу."""
    root = Path(base) / "storage"
    out, seen = [], set()
    try:
        files = list(root.rglob("skill-market.json"))
    except OSError:
        return out
    for f in files:
        data = _read_json(f, limit=20_000_000)
        if not isinstance(data, dict):
            continue
        for v in data.values():
            if not isinstance(v, dict):
                continue
            skills = ((v.get("primaryList") or {}).get("skills")) if isinstance(v.get("primaryList"), dict) else None
            for sk in (skills or []) + ((v.get("featured") or {}).get("skills") or []):
                if not isinstance(sk, dict) or not isinstance(sk.get("name"), str):
                    continue
                name = sk["name"]
                if name in seen:
                    continue
                seen.add(name)
                out.append({"name": name, "display_name": sk.get("display_name_en") or sk.get("display_name_zh") or name,
                            "description": sk.get("description_en") or sk.get("description_zh") or "",
                            "icon": sk.get("icon") or "", "source": "market", "disabled": False,
                            "user_invocable": True, "installed": False})
    out.sort(key=lambda x: x["name"])
    return out


def list_skills(base):
    if base is None:
        return []
    con, tmp = _connect(base)
    if con is None:
        return []
    try:
        rows = con.execute(
            """
            select name, display_name, source, description, disabled, user_invocable
            from local_skills order by source, name
            """).fetchall()
    except sqlite3.Error:
        _close(con, tmp)
        return []
    out = [{"name": r["name"], "display_name": r["display_name"] or "", "source": r["source"] or "",
            "description": (r["description"] or "").strip(), "disabled": bool(r["disabled"]),
            "user_invocable": bool(r["user_invocable"]), "installed": True} for r in rows]
    _close(con, tmp)
    names = {x["name"] for x in out}
    out += [m for m in _skills_market(base) if m["name"] not in names]
    return out


# ── експерти й скіли як агенти (тексти інструкцій) ─────────────────────────

_EXPERT_CACHE = {}


def _expert_has_file(base, e):
    """Чи є в кеші повний markdown-інструктаж експерта (інакше — лише базова роль)."""
    plugin, agent = str(e.get("plugin") or ""), str(e.get("agentName") or "")
    if not plugin or not re.match(r"^[A-Za-z0-9_.-]+$", plugin) or not re.match(r"^[A-Za-z0-9_.-]+$", agent):
        return False
    try:
        root = Path(base) / "plugins" / "cache" / "experts" / plugin
        if root.is_dir() and any(root.glob("*/agents/%s.md" % agent)):
            return True
        cache_root = Path(base) / "plugins" / "cache" / "experts"
        return bool(cache_root.is_dir() and any(cache_root.glob("*/**/agents/%s.md" % agent)))
    except OSError:
        return False


def expert_prompt(base, expert_id):
    """Системні інструкції експерта WorkBuddy (markdown із кешу плагінів)."""
    if base is None or not isinstance(expert_id, str) or not re.match(r"^[A-Za-z0-9_.-]{1,80}$", expert_id):
        return None
    if expert_id in _EXPERT_CACHE:
        return _EXPERT_CACHE[expert_id]
    man = _read_json(Path(base) / "app" / "cache" / "experts" / "manifest.json", limit=8_000_000)
    items = man.get("experts") if isinstance(man, dict) else None
    e = next((x for x in (items or []) if isinstance(x, dict) and x.get("id") == expert_id), None)
    if not e:
        return None
    plugin = str(e.get("plugin") or "")
    agent = str(e.get("agentName") or "") or expert_id
    text, src = "", "meta"
    if re.match(r"^[A-Za-z0-9_.-]+$", plugin) and re.match(r"^[A-Za-z0-9_.-]+$", agent):
        cands = []
        cache_root = Path(base) / "plugins" / "cache" / "experts"
        for root in (cache_root, Path(base) / "plugins" / "marketplaces" / "experts" / "plugins"):
            p = root / plugin
            if p.is_dir():
                cands += sorted(p.glob("*/agents/%s.md" % agent), reverse=True)
                cands.append(p / "agents" / ("%s.md" % agent))
        # експерт може лежати в іншому паку (напр. design-experts/agents/ui-designer.md)
        try:
            if cache_root.is_dir():
                cands += sorted(cache_root.glob("*/**/agents/%s.md" % agent), reverse=True)
        except OSError:
            pass
        for f in cands:
            try:
                if f.is_file():
                    raw = f.read_text(encoding="utf-8", errors="replace")
                    raw = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw, count=1, flags=re.S)
                    text = raw.strip()[:12000]
                    if text:
                        src = "file"
                        break
            except OSError:
                continue
    if not text:
        text = ("You are an expert: %s (%s). %s" % (_loc(e.get("profession")) or expert_id, _loc(e.get("displayName")), _loc(e.get("description")))).strip()
    out = {"id": expert_id, "name": _loc(e.get("displayName")), "profession": _loc(e.get("profession")), "prompt": text, "source": src}
    _EXPERT_CACHE[expert_id] = out
    return out


def skill_content(base, name):
    """Текст SKILL.md скіла WorkBuddy (за назвою з local_skills)."""
    if base is None or not isinstance(name, str) or not re.match(r"^[A-Za-z0-9_.-]{1,120}$", name):
        return None
    con, tmp = _connect(Path(base))
    row = None
    if con is not None:
        try:
            row = con.execute("select name, display_name, description, file_path from local_skills where name = ?", (name,)).fetchone()
        except sqlite3.Error:
            row = None
        _close(con, tmp)
    if not row:
        return None
    path = Path(str(row["file_path"] or ""))
    try:
        trusted = path.is_absolute() and path.name.lower() == "skill.md" and path.resolve() == path and path.resolve().is_relative_to(Path(base).resolve()) and path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size <= 2_000_000
    except (OSError,ValueError):
        trusted = False
    if not trusted:
        return {"name": row["name"], "display": row["display_name"] or row["name"], "prompt": str(row["description"] or "")[:8000], "path": "", "source":"meta"}
    text = ""
    try:
        if path.is_file():
            raw = path.read_text(encoding="utf-8", errors="replace")
            raw = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw, count=1, flags=re.S)
            text = raw.strip()[:8000]
    except OSError:
        pass
    if not text:
        text = str(row["description"] or "")
    return {"name": row["name"], "display": row["display_name"] or row["name"], "prompt": text, "path": str(path),
            "source": "file" if text and path.is_file() else "meta"}


# ── моделі ──────────────────────────────────────────────────────────────────

def _display_origin(url):
    try:
        u=urllib.parse.urlsplit(url)
        if u.scheme not in ("https","http") or not u.hostname or u.username or u.password: return "", "", 0
        host=u.hostname;port=u.port or (443 if u.scheme=="https" else 80)
        shown=("["+host+"]") if ":" in host else host
        return u.scheme+"://"+shown+(":"+str(u.port) if u.port else ""), host, port
    except (ValueError,TypeError): return "", "", 0


def local_models(base):
    """Записи з models.json — те, що WorkBuddy показує як Custom."""
    raw = _read_json(base / "models.json") if base else None
    items = raw if isinstance(raw, list) else (raw.get("models") if isinstance(raw, dict) else None)
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        url = item.get("url") if isinstance(item.get("url"), str) else ""
        url, host, port = _display_origin(url)
        out.append({
            "id": item["id"], "name": item.get("name") or item["id"],
            "vendor": item.get("vendor") or "", "url": url, "host": host, "port": port,
            "local": host in ("127.0.0.1", "localhost", "::1"),
            "online": None, "context": item.get("contextWindow") or item.get("maxInputTokens") or 0,
            "vision": bool(item.get("supportsImages")), "tools": bool(item.get("supportsToolCall")),
        })
    return out


def cloud_models(base):
    """Каталог хмарних моделей WorkBuddy з останнього знімка продукту."""
    if base is None:
        return []
    folder = base / "product-snapshots"
    try:
        files = [f for f in folder.glob("acc-product-config-v3-*.json") if f.is_file() and not f.is_symlink()]
        files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    except OSError:
        return []
    if not files:
        return []
    data = _read_json(files[0], MAX_SNAPSHOT)
    items = data.get("models") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out = []
    for m in items:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or m.get("disabled"):
            continue
        mid = m["id"]
        credits = m.get("credits") if isinstance(m.get("credits"), str) else ""
        out.append({
            "id": mid, "name": m.get("name") or mid, "credits": credits.strip(),
            "free": bool(credits) and bool(_FREE.match(credits.strip())),
            "custom": mid.startswith("custom-local:"),
            "vendor": m.get("vendor") if isinstance(m.get("vendor"), str) else "",
            "context": m.get("maxInputTokens") or 0,
            "vision": bool(m.get("supportsImages")), "tools": bool(m.get("supportsToolCall")),
            "reasoning": bool(m.get("reasoning")),
            "description": (m.get("descriptionEn") or m.get("descriptionZh") or "")[:240],
        })
    return out


# ── експерти й конектори (каталоги WorkBuddy, лише читання) ──────────────────

_CACHE = {"experts_mtime": 0.0, "experts": None, "conn_mtime": 0.0, "connectors": None}
_AVATAR_CDN = "https://openplatform-cdn.codebuddy.ai/public/experts"
_ICONS_DIR = Path(__file__).resolve().parent.parent / "ui" / "assets" / "wb-connectors"


def _loc(value):
    if isinstance(value, dict):
        return value.get("en") or value.get("zh") or ""
    return value if isinstance(value, str) else ""


_BILLING_URL = "https://www.codebuddy.ai/profile/plan"
_PRICING_URL = "https://www.workbuddy.ai/pricing/"
_ALLOWED_HOSTS = ("www.codebuddy.ai", "codebuddy.ai", "www.workbuddy.ai", "workbuddy.ai")


def account(base):
    """Акаунт WorkBuddy із локального знімка застосунку (пошта, план) + посилання на оплату."""
    out = {"email": "", "plan": "", "is_pro": False, "type": "", "uid": "",
           "billing_url": _BILLING_URL, "pricing_url": _PRICING_URL}
    if base is None:
        return out
    data = _read_json(base / "storage" / "skeleton" / "account-snapshot.json", limit=200_000)
    prim = data.get("primary") if isinstance(data, dict) else None
    if isinstance(prim, dict):
        out.update({"email": prim.get("nickname") or "", "uid": prim.get("uid") or "",
                    "plan": prim.get("editionType") or "", "is_pro": bool(prim.get("isPro")), "type": prim.get("type") or ""})
    return out


_checkin_cache = {"key": "", "data": None}
_CHECKIN_RX = re.compile(r'"timestamp":"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})[^"]*".*?\[Checkin\] fetchCheckinStatus success",(\{[^}]*\})')


def checkins(base):
    """Історія денних чекінів WorkBuddy з журналів застосунку (по днях)."""
    if base is None:
        return {"days": []}
    base = Path(base)
    logs = base / "logs"
    files = []
    for name in ("main.log", "main.old.log"):
        f = logs / name
        if f.is_file():
            files.append(f)
    try:
        for d in logs.iterdir():
            if d.is_dir() and re.match(r"^\d{4}-\d{2}-\d{2}$", d.name):
                for f in d.glob("*.log"):
                    try:
                        if f.stat().st_size < 40_000_000:
                            files.append(f)
                    except OSError:
                        pass
    except OSError:
        pass
    key = "|".join("%s:%s" % (f, int(f.stat().st_mtime)) for f in files)
    if _checkin_cache["key"] == key and _checkin_cache["data"] is not None:
        return _checkin_cache["data"]
    days = {}
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _CHECKIN_RX.finditer(text):
            stamp, payload = m.group(1), m.group(2)
            try:
                data = json.loads(payload)
            except ValueError:
                continue
            day = stamp[:10]
            prev = days.get(day)
            rec = {"date": day, "checked": bool(data.get("today_checked_in")), "credit": data.get("today_credit"),
                   "streak": data.get("streak_days"), "cumulative": data.get("cumulative_days"), "at": stamp}
            # протягом дня буває кілька записів: «отримано» має пріоритет над пізнішим «не отримано»,
            # але сума бонусу береться з найновішого запису
            if prev is None:
                days[day] = rec
            elif rec["checked"] or not prev.get("checked"):
                keep = bool(prev.get("checked"))
                days[day] = {**(prev if keep and not rec["checked"] else rec),
                             "checked": keep or rec["checked"],
                             "credit": rec.get("credit") if rec.get("credit") is not None else prev.get("credit"),
                             "at": max(stamp, prev.get("at", ""))}
    out = {"days": sorted(days.values(), key=lambda x: x["date"])}
    _checkin_cache.update({"key": key, "data": out})
    return out


def experts(base):
    """Каталог експертів WorkBuddy: manifest.json у кеші застосунку (448 записів)."""
    if base is None:
        return {"categories": [], "items": []}
    path = base / "app" / "cache" / "experts" / "manifest.json"
    try:
        st = path.stat()
    except OSError:
        return {"categories": [], "items": []}
    if _CACHE["experts"] is not None and _CACHE["experts_mtime"] == st.st_mtime:
        return _CACHE["experts"]
    data = _read_json(path, limit=8_000_000)
    if not isinstance(data, dict):
        return {"categories": [], "items": []}
    cats = []
    for c in data.get("categories") or []:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            nm = c.get("name") if isinstance(c.get("name"), dict) else {}
            cats.append({"id": c["id"], "name": nm.get("en") or nm.get("zh") or c["id"]})
    items = []
    for e in data.get("experts") or []:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        av = e.get("avatar") if isinstance(e.get("avatar"), str) else ""
        if av.startswith("/"):
            av = _AVATAR_CDN + av
        tags = []
        for t in (e.get("tags") or [])[:6]:
            label = _loc(t)
            if label:
                tags.append(label)
        items.append({
            "id": e["id"], "name": _loc(e.get("displayName")), "profession": _loc(e.get("profession")),
            "description": _loc(e.get("description")), "category": e.get("categoryId") or "",
            "tags": tags, "type": e.get("expertType") or "", "avatar": av,
            "prompt": _loc(e.get("defaultInitPrompt")), "instr": _expert_has_file(base, e),
        })
    out = {"categories": cats, "items": items}
    _CACHE.update({"experts_mtime": st.st_mtime, "experts": out})
    return out


def _connector_states(base):
    """Підключені конектори з локального стану WorkBuddy (лише читання)."""
    enabled, ever = set(), set()
    folder = base / "connectors"
    try:
        for d in folder.iterdir():
            if not d.is_dir():
                continue
            st = d / "connector-states.v3.json"
            if not st.is_file():
                continue
            data = _read_json(st, limit=1_000_000)
            if isinstance(data, dict):
                enabled.update(x for x in (data.get("enabled") or []) if isinstance(x, str))
                ever.update(x for x in (data.get("everConnected") or []) if isinstance(x, str))
    except OSError:
        pass
    return enabled, ever


def connectors(base):
    """Каталог конекторів WorkBuddy (marketplace.json + plugin.json) і стан підключення."""
    if base is None:
        return {"items": [], "enabled": []}
    root = base / "connectors-marketplace-sources" / "workbuddy-connector-plugins-official"
    mp_path = root / ".codebuddy-plugin" / "marketplace.json"
    try:
        st = mp_path.stat()
    except OSError:
        return {"items": [], "enabled": []}
    if _CACHE["connectors"] is not None and _CACHE["conn_mtime"] == st.st_mtime:
        return _CACHE["connectors"]
    mp = _read_json(mp_path, limit=2_000_000)
    enabled, ever = _connector_states(base)
    items, seen = [], set()
    for p in (mp.get("plugins") or []) if isinstance(mp, dict) else []:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str):
            continue
        name = p["name"]
        if name in seen:
            continue
        seen.add(name)
        src = str(p.get("source") or "")
        folder = None
        if src:
            rel = src[2:] if src.startswith("./") else src
            parts = [x for x in rel.replace("\\", "/").split("/") if x and x not in (".", "..")]
            cand = root.joinpath(*parts)
            if cand.is_dir():
                folder = cand
        display, desc = {}, ""
        if folder is not None:
            pj = _read_json(folder / ".codebuddy-plugin" / "plugin.json", limit=500_000)
            if isinstance(pj, dict):
                ext = (pj.get("extensions") or {}).get("ai.workbuddy") or {}
                display = ext.get("display") if isinstance(ext.get("display"), dict) else {}
                desc = display.get("description_en") or display.get("description_zh") or pj.get("description") or ""
        icon = ""
        for ext in ("png", "svg", "jpg", "webp"):
            if (_ICONS_DIR / (name + "." + ext)).is_file():
                icon = "/ui/assets/wb-connectors/%s.%s" % (name, ext)
                break
        items.append({
            "id": name, "name": display.get("name_en") or display.get("name") or p.get("name") or name,
            "name_zh": display.get("name_zh") or "", "description": desc or p.get("description") or "",
            "icon": icon, "enabled": name in enabled, "ever_connected": name in ever,
            "auth": ((display.get("auth") or {}).get("mode") if isinstance(display.get("auth"), dict) else "") or "",
        })
    out = {"items": items, "enabled": sorted(enabled)}
    _CACHE.update({"conn_mtime": st.st_mtime, "connectors": out})
    return out


# ── огляд ───────────────────────────────────────────────────────────────────

def _checkin(base):
    log = base / "logs" / "main.log"
    try:
        size = log.stat().st_size
        with log.open("rb") as fh:
            if size > 400_000:
                fh.seek(size - 400_000)
            data = fh.read(400_000).decode("utf-8", "replace")
    except OSError:
        return None
    found = None
    for line in data.splitlines():
        if "fetchCheckinStatus success" not in line:
            continue
        try:
            obj = json.loads(line)
            msg = obj.get("message")
            info = msg[1] if isinstance(msg, list) and len(msg) > 1 and isinstance(msg[1], dict) else None
        except (ValueError, IndexError):
            continue
        if info is not None:
            found = {"credit": info.get("today_credit"), "checked_in": bool(info.get("today_checked_in")),
                     "streak_days": info.get("streak_days"), "at": obj.get("timestamp")}
    return found


def overview(base):
    if base is None:
        return {"present": False}
    launch = _read_json(base / "last-launch.json")
    models = local_models(base)
    chats = list_chats(base, limit=300)
    skills = list_skills(base)
    cloud = cloud_models(base)
    used = [c["used"] for c in chats if isinstance(c.get("used"), int)]
    return {
        "present": True,
        "version": launch.get("version") if isinstance(launch, dict) else "",
        "launched_at": launch.get("timestamp") if isinstance(launch, dict) else "",
        "chats": len(chats),
        "skills": len(skills),
        "skills_disabled": sum(1 for s in skills if s["disabled"]),
        "local_models": len(models),
        "local_models_online": sum(1 for m in models if m["online"]),
        "cloud_models": len([m for m in cloud if not m["custom"]]),
        "cloud_free": len([m for m in cloud if m["free"] and not m["custom"]]),
        "tokens_used": sum(used) if used else 0,
        "checkin": _checkin(base),
    }


# ── HTTP-маршрути ───────────────────────────────────────────────────────────

def register(app, hub=None):
    from fastapi import Body, HTTPException
    if hub is not None and getattr(getattr(hub, "paths", None), "public_install", False):
        import wb_cli
        wb_cli.configure_host_paths(hub.paths)

    _gw_cache = {"at": 0.0, "data": None}

    def _gateway_cached():
        """Стан шлюзу з коротким кешем (5 с): перевірка ключа не робиться на кожен запит."""
        import time as _t
        if _gw_cache["data"] is not None and _t.time() - _gw_cache["at"] < 5:
            return dict(_gw_cache["data"])
        data = _gateway()
        _gw_cache.update({"at": _t.time(), "data": dict(data)})
        return data

    def _gateway():
        """Стан власного шлюзу Hub (MistralEmber): що з моделей WorkBuddy реально працює."""
        try:
            import wb_llm
            return wb_llm.status(hub, verify=False)
        except Exception as e:
            return {"configured": False, "verified": False, "ready": False, "error": str(e), "port": 0, "models": []}

    @app.get("/api/wb/overview")
    def wb_overview():
        data = overview(data_dir())
        gw = _gateway_cached()
        data["gateway"] = {"ready": bool(gw.get("ready")), "configured": bool(gw.get("configured")),
                           "error": gw.get("error") or "", "port": gw.get("port") or 0,
                           "models": len(gw.get("models") or [])}
        data["account"] = account(data_dir())
        data["cli"] = _cli(False)
        return {"ok": True, **data}

    @app.get("/api/wb/chats")
    def wb_chats(q: str = "", limit: int = 80, light: int = 0):
        base = data_dir()
        if base is None:
            return {"ok": True, "present": False, "chats": []}
        chats = list_chats(base, q, limit, light=bool(light))
        out = {"ok": True, "present": True, "chats": chats}
        if light:
            try:
                out["stamp"] = _chats_stamp(base)
            except Exception:
                out["stamp"] = 0
        return out

    import threading
    resume_busy=threading.Lock()

    def _assert_resume_target(sid):
        """Only the selected non-deleted original session's metadata; no history or credentials."""
        if not _SID.fullmatch(sid or ""):
            raise HTTPException(status_code=400, detail="Некоректний ідентифікатор сесії")
        base=data_dir()
        if base is None: raise HTTPException(status_code=404, detail="Сесію не знайдено")
        # Validate just this session's row: do not load messages, credentials or config.
        db=Path(base)/"workbuddy.db"
        if db.resolve()!=db or not db.is_file() or db.stat().st_nlink!=1:
            raise HTTPException(status_code=404, detail="Сесію не знайдено")
        try:
            con=sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=2)
            try:
                recognized=con.execute("select 1 from sessions where id=? and (deleted_at is null or deleted_at in ('','-1'))",(sid,)).fetchone()
            finally:con.close()
        except sqlite3.Error: raise HTTPException(status_code=409, detail="Не вдалося перевірити сесію")
        if not recognized: raise HTTPException(status_code=404, detail="Сесію не знайдено")
        import wb_sync
        if wb_sync._wb_running():
            raise HTTPException(status_code=409,detail="Закрийте WorkBuddy перед відновленням цієї сесії в CLI.")

    @app.post("/api/wb/chats/{sid}/resume-cli")
    def wb_chat_resume_cli(sid: str):
        _assert_resume_target(sid)
        if resume_busy.locked(): raise HTTPException(status_code=409,detail="Дочекайтеся завершення запиту.")
        import wb_cli
        try: wb_cli.open_resume_console(sid)
        except wb_cli.WbCliError as exc: raise HTTPException(status_code=400,detail=str(exc))
        return {"ok":True,"state":"handoff","session_id":sid,"resumed":None}

    @app.post("/api/wb/chats/{sid}/continue")
    def wb_chat_continue(sid:str,payload:dict=Body(...)):
        """An explicit owner text turn; no import, retry, local transcript writes or session fallback."""
        if set(payload)!={"text"} or not isinstance(payload.get("text"),str) or not payload["text"].strip() or len(payload["text"])>20000:
            raise HTTPException(status_code=400,detail="Введіть лише текст повідомлення до 20 000 символів.")
        if not resume_busy.acquire(blocking=False):
            raise HTTPException(status_code=409,detail="Уже виконується продовження сесії.")
        import wb_cli
        try:
            _assert_resume_target(sid)
            result=wb_cli.resume_text(sid,payload["text"])
            if result.get("session_id")!=sid or result.get("resumed") is not True:
                raise HTTPException(status_code=409,detail="CLI не підтвердив ID відповіді.")
            return {"ok":True,**result}
        except wb_cli.WbCliError as exc:raise HTTPException(status_code=409,detail=str(exc))
        finally:resume_busy.release()

    
    @app.post("/api/wb/chats/{sid}/import")
    def wb_chat_import(sid: str):
        """Створити повноцінний чат Hub із сесії WorkBuddy (ті самі повідомлення й модель)."""
        if hub is None:
            raise HTTPException(status_code=400, detail="Hub недоступний")
        base = data_dir()
        if base is None:
            raise HTTPException(status_code=404, detail="Теку даних WorkBuddy не знайдено.")
        info = read_chat(base, sid, limit=200)
        if info is None:
            raise HTTPException(status_code=404, detail="Чат WorkBuddy не знайдено")
        try:
            import wb_chats
            chat = wb_chats.import_chat(hub, base, info)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)[:200])
        return {"ok": True, "chat": {"id": chat["id"], "name": chat.get("name"), "wb_session": sid}}

    @app.post("/api/wb/chats/{sid}/writeback")
    def wb_chat_writeback(sid: str, payload: dict = Body(...)):
        """Дописати нові повідомлення чату Hub у сесію WorkBuddy (явна дія)."""
        base = data_dir()
        if base is None or hub is None:
            raise HTTPException(status_code=400, detail="Немає даних WorkBuddy")
        cid = str((payload or {}).get("chat") or "").strip()
        chat = hub.chats.get(cid) if hasattr(hub, "chats") else None
        if not chat:
            raise HTTPException(status_code=404, detail="Чат Hub не знайдено")
        session = str(chat.get("wb_session") or "").strip()
        if not _SID.fullmatch(sid) or sid != session:
            raise HTTPException(status_code=409, detail="Цей чат Hub не прив’язаний до обраної сесії WorkBuddy.")
        since = int((payload or {}).get("since") or 0) or int(chat.get("wb_sync_upto") or 0)
        try:
            import wb_sync
            msgs = [m for m in hub.chats.messages(cid) if int(m.get("id") or 0) > since]
            if not msgs:
                return {"ok": True, "appended": 0, "message": "Нових повідомлень для синхронізації немає"}
            pairs = wb_sync.seeded_pairs(msgs)
            res = wb_sync.write_back(base, sid, session, pairs)
            last_id = max(int(m.get("id") or 0) for m in msgs)
            with hub.chats.lock:
                c = hub.chats.items.get(cid)
                if c is not None:
                    c["wb_sync_upto"] = last_id
                hub.chats._save()
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)[:200])
        return {"ok": True, **res}

    @app.get("/api/wb/chats/{sid}")
    def wb_chat(sid: str):
        base = data_dir()
        if base is None:
            raise HTTPException(status_code=404, detail="Теку даних WorkBuddy не знайдено.")
        if not _SID.match(sid):
            raise HTTPException(status_code=400, detail="Некоректний ідентифікатор чату.")
        chat = read_chat(base, sid)
        if chat is None:
            raise HTTPException(status_code=404, detail="Чат не знайдено або його історія недоступна.")
        return {"ok": True, "chat": chat}

    @app.post("/api/wb/open-url")
    def wb_open_url(payload: dict = Body(...)):
        """Відкрити сторінку codebuddy.ai / workbuddy.ai у браузері (оплата, план)."""
        url = str((payload or {}).get("url") or "").strip()
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if not url.startswith("https://") or host not in _ALLOWED_HOSTS:
            raise HTTPException(status_code=400, detail="Дозволені лише сторінки codebuddy.ai / workbuddy.ai")
        try:
            if os.name == "nt":
                os.startfile(url)
            else:
                import webbrowser
                webbrowser.open(url)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"ok": True}

    @app.get("/api/wb/billing")
    def wb_billing_get(refresh: int = 0):
        """Локальний стан акаунта (план, пошта, денний бонус) — без токенів і без запитів до хмари."""
        try:
            import wb_billing
            return {"ok": True, **wb_billing.billing(base=data_dir())}
        except Exception as e:
            return {"ok": True, "account": {}, "checkin": {}, "error": str(e)[:160],
                    "billing_url": wb_billing.BILLING_URL, "pricing_url": wb_billing.PRICING_URL}

    @app.get("/api/wb/expert-prompt")
    def wb_expert_prompt(id: str = ""):
        """Повні інструкції експерта: спершу офіційний маркетплейс, інакше — локальний кеш WorkBuddy."""
        try:
            import wb_experts
            text = wb_experts.persona_for_cli(id)
            if text:
                return {"ok": True, "expert": {"id": id, "prompt": text, "source": "market"}}
        except Exception:
            pass
        return {"ok": True, "expert": expert_prompt(data_dir(), id)}

    @app.post("/api/wb/skill-open")
    def wb_skill_open(payload: dict = Body(...)):
        """Відкрити теку встановленого скіла WorkBuddy (лише читання, без копіювання)."""
        name = str((payload or {}).get("name") or "").strip()
        info = skill_content(data_dir(), name)
        if not info:
            raise HTTPException(status_code=404, detail="Скіл не знайдено")
        path = str(info.get("path") or "")
        if not path or not os.path.isfile(path):
            raise HTTPException(status_code=404, detail="Файл скіла недоступний")
        try:
            folder = os.path.dirname(path)
            if os.name == "nt":
                os.startfile(folder)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"ok": True, "path": path}

    @app.get("/api/wb/skill-content")
    def wb_skill_content(name: str = ""):
        return {"ok": True, "skill": skill_content(data_dir(), name)}

    @app.post("/api/wb/enhance")
    def wb_enhance(payload: dict = Body(...)):
        """Поліпшити промпт користувача (зірочка в композері, як у WorkBuddy)."""
        text = str((payload or {}).get("text") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="Порожній запит")
        model = str((payload or {}).get("model") or "hy4flash-free").strip()
        try:
            import wb_cli, wb_llm
            if wb_cli.status().get("logged_in") is False:
                raise HTTPException(status_code=400, detail="Увійдіть в акаунт WorkBuddy")
            instr = ("Rewrite the user's prompt so it is clearer, more specific and more effective for an AI assistant. "
                     "Write the result in the SAME language as the user's prompt (never translate it), keep the intent, "
                     "keep it concise (max ~120 words), add structure if helpful. "
                     "Return ONLY the improved prompt text, without quotes or explanations.\n\nUser prompt:\n" + text[:6000])
            out = wb_llm.call(hub, model, instr, timeout=120, opts={"model": model, "simple": True})
            return {"ok": True, "text": str(out or "").strip()[:6000], "model": model}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/wb/checkins")
    def wb_checkins():
        base = data_dir()
        if base is None:
            return {"ok": True, "present": False, "days": []}
        return {"ok": True, "present": True, **checkins(base)}

    @app.get("/api/wb/experts")
    def wb_experts(refresh: int = 0):
        """Експерти WorkBuddy з офіційного маркетплейсу (повні інструкції завантажуються окремо)."""
        try:
            import wb_experts
            its = wb_experts.items(bool(refresh))
            cats = wb_experts.categories(bool(refresh))
            return {"ok": True, "present": True, "source": "market", "items": its, "categories": cats}
        except Exception as e:
            base = data_dir()
            data = experts(base) if base is not None else {"categories": [], "items": []}
            return {"ok": True, "present": base is not None, "source": "local", "error": str(e)[:160], **data}

    @app.get("/api/wb/expert")
    def wb_expert_full(id: str = "", refresh: int = 0):
        """Один експерт із ПОВНИМ текстом інструкцій (маркетплейс, кеш на диску)."""
        try:
            import wb_experts
            e = wb_experts.expert(id, bool(refresh))
        except Exception as ex:
            raise HTTPException(status_code=400, detail=str(ex))
        if not e:
            raise HTTPException(status_code=404, detail="Експерта не знайдено")
        return {"ok": True, "expert": e}

    @app.get("/api/wb/expert-avatar")
    def wb_expert_avatar(name: str = "", b64: int = 0):
        """Аватар експерта (кеш на диску). UI вставляє його як data: URL — без ключа в <img>."""
        try:
            import wb_experts
            raw = wb_experts.avatar(name)
        except Exception:
            raise HTTPException(status_code=404, detail="Аватар недоступний")
        if b64:
            import base64
            return {"ok": True, "data": base64.b64encode(raw).decode("ascii")}
        from fastapi.responses import Response
        return Response(content=raw, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})

    @app.get("/api/wb/connectors/info")
    def wb_connector_info():
        """Коротка довідка: скільки конекторів CLI може авторизувати сам, скільки — лише WorkBuddy."""
        base = data_dir()
        try:
            import wb_connectors
            srv = wb_connectors.servers(base) if base is not None else {}
            cli_ok = [k for k in srv if wb_connectors.cli_oauth_ok(base, k)]
            return {"ok": True, "total": len(srv), "cli": len(cli_ok), "workbuddy": len(srv) - len(cli_ok)}
        except Exception as e:
            return {"ok": True, "total": 0, "cli": 0, "workbuddy": 0, "error": str(e)[:120]}

    @app.get("/api/wb/connectors")
    def wb_connectors():
        """Каталог конекторів + що вже додано в конфіг офіційного CLI."""
        base = data_dir()
        if base is None:
            return {"ok": True, "present": False, "items": [], "enabled": [], "hub_enabled": []}
        data = connectors(base)
        try:
            import wb_connectors
            listed = set(wb_connectors.enabled())
            proxied = set(wb_connectors.servers(base))
        except Exception:
            listed, proxied = set(), set()
        try:
            import wb_connectors as _wc2
            cli_ok = {c["id"]: _wc2.cli_oauth_ok(base, c["id"]) for c in data["items"]}
            connected = {}  # OAuth status is displayed by the official client, not inferred from credentials.
        except Exception:
            cli_ok, connected = {}, {}
        items = [{**c, "hub_enabled": c["id"] in listed, "in_cli": c["id"] in listed,
                  "proxy": c["id"] in proxied, "cli_oauth": bool(cli_ok.get(c["id"])),
                  "cli_connected": None,
                  "hub_oauth": (c["id"] in proxied and not cli_ok.get(c["id"]))} for c in data["items"]]
        return {"ok": True, "present": True, "items": items, "enabled": data["enabled"], "hub_enabled": sorted(listed)}

    @app.post("/api/wb/connectors/add")
    def wb_connector_add(payload: dict = Body(...)):
        """Додати конектор у конфіг офіційного CLI (авторизацію веде сам CLI)."""
        cid = str((payload or {}).get("id") or "").strip()
        try:
            import wb_connectors
            info = wb_connectors.add_to_cli(cid, data_dir())
            msg = {
                "ok": "Конектор додано — CLI підключив його",
                "auth": "Конектор додано. CLI показує, що потрібна авторизація — відкрийте WorkBuddy · Конектори",
                "failed": "Конектор додано, але CLI не зміг підключитися (можливо, не активований у WorkBuddy)",
                "missing": "Конектор додано в конфіг CLI, але у списку він ще не з'явився",
            }.get(info.get("health") or "", "Конектор додано")
            return {"ok": True, "hint": msg, **info}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/wb/connectors/remove")
    def wb_connector_remove(payload: dict = Body(...)):
        cid = str((payload or {}).get("id") or "").strip()
        try:
            import wb_connectors
            return {"ok": True, **wb_connectors.remove_from_cli(cid)}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/wb/connectors/open-console")
    def wb_connector_open_console(payload: dict = Body(...)):
        """Відкрити сторінку підключення конектора (та сама, що відкриває CLI)."""
        cid = str((payload or {}).get("id") or "").strip()
        try:
            import wb_connectors
            url = wb_connectors.open_console_connect(cid)
            return {"ok": True, "url": url}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/wb/connectors/auth")
    def wb_connector_auth(payload: dict = Body(...)):
        """Авторизувати конектор через офіційний CLI: він сам відкриє браузер (OAuth)."""
        cid = str((payload or {}).get("id") or "").strip()
        try:
            import wb_connectors
            return {"ok": True, **wb_connectors.auth_start(cid)}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/wb/connectors/auth")
    def wb_connector_auth_state():
        try:
            import wb_connectors
            return {"ok": True, **wb_connectors.auth_state()}
        except Exception as e:
            return {"ok": True, "state": "error", "error": str(e)[:160]}

    @app.post("/api/wb/connectors/open-workbuddy")
    def wb_connector_open_wb():
        try:
            import wb_connectors
            wb_connectors.open_workbuddy_connectors()
            return {"ok": True}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))


    @app.get("/api/wb/skills")
    def wb_skills():
        base = data_dir()
        if base is None:
            return {"ok": True, "present": False, "skills": []}
        return {"ok": True, "present": True, "skills": list_skills(base)}

    def _cli(refresh=False):
        """Стан офіційного CLI WorkBuddy (власний вхід /login, не сеанс застосунку)."""
        try:
            import wb_cli
            return wb_cli.status(refresh=refresh)
        except Exception:
            # A failure to read an official CLI status is not a verified sign-out.
            return {"found": False, "logged_in": None, "error": "CLI status unavailable", "version": "", "entry": "", "node": ""}

    @app.get("/api/wb/models")
    def wb_models(cli: int = 0, verify: int = 0):
        # Passive on all GETs, including old bookmarks carrying verify=1.
        import wb_catalog
        base = data_dir()
        gw = _gateway_cached()
        cli_state = _cli(False)
        local = [{**m, "usable": bool(m.get("usable") and cli_state.get("found"))}
                 for m in gw.get("entries", [])]
        cloud = wb_catalog.rows(cli_state, cloud_models(base))
        return {"ok": True, "present": bool(base is not None or cli_state.get("found") or local),
                "local": local, "cloud": cloud, "gateway": {k: v for k, v in gw.items() if k != "entries"},
                "cli": cli_state, "account": account(base) if base is not None else {}, "local_reason": ""}

    def _login_state():
        try:
            import wb_cli
            return wb_cli.login_state()
        except Exception as e:
            return {"state": "error", "error": str(e), "running": False, "started": 0.0}

    @app.get("/api/wb/cli/runs")
    def wb_cli_runs(request: Request):
        from pet_host_routes import _local_origin
        from starlette.responses import JSONResponse
        if hub is None or _local_origin(request,hub,owner=False) is None:
            raise HTTPException(status_code=403,detail="Local Hub required")
        import wb_runs
        return JSONResponse({"ok":True,**wb_runs.snapshot()},headers={"Cache-Control":"no-store, private"})

    @app.post("/api/wb/cli/interrupt")
    async def wb_cli_interrupt(request: Request):
        from pet_host_routes import _local_origin
        if hub is None or _local_origin(request,hub,owner=True) is None:
            raise HTTPException(status_code=403,detail="Local owner required")
        if request.headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":raise HTTPException(status_code=415,detail="JSON required")
        import wb_runs,wb_preferences
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>150:raise HTTPException(status_code=413,detail="Too large")
            raw.extend(chunk)
        try:
            obj=json.loads(raw,object_pairs_hook=wb_preferences._unique)
            if type(obj) is not dict or set(obj) not in ({"id","confirm"},{"id","chat_id","confirm"}) or obj["confirm"] is not True or ("chat_id" in obj and type(obj["chat_id"]) is not str):raise ValueError()
            stopped=wb_runs.interrupt(obj["id"],obj.get("chat_id"))
        except (ValueError,UnicodeError):raise HTTPException(status_code=400,detail="Invalid Hub run")
        return {"ok":True,"stopped":stopped}

    @app.post("/api/wb/cli/terminal")
    async def wb_cli_terminal(request: Request):
        from pet_host_routes import _local_origin
        from starlette.concurrency import run_in_threadpool
        from starlette.responses import JSONResponse
        import wb_terminal,wb_preferences
        if hub is None or _local_origin(request,hub,owner=True) is None:raise HTTPException(status_code=403,detail="Local owner required")
        if request.headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":raise HTTPException(status_code=415,detail="JSON required")
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>320:raise HTTPException(status_code=413,detail="Too large")
            raw.extend(chunk)
        try:
            data=json.loads(raw,object_pairs_hook=wb_preferences._unique)
            screen=await run_in_threadpool(wb_terminal.run,data)
        except (UnicodeError,ValueError):raise HTTPException(status_code=400,detail="Invalid or expired terminal action")
        except RuntimeError:raise HTTPException(status_code=409,detail="Official terminal unavailable")
        return JSONResponse(screen,headers={"Cache-Control":"no-store, private","Pragma":"no-cache"})

    @app.post("/api/wb/cli/native-console")
    async def wb_cli_native_console(request: Request):
        from pet_host_routes import _local_origin,_exact_body
        from starlette.concurrency import run_in_threadpool
        import wb_cli
        if hub is None or _local_origin(request,hub,owner=True) is None:raise HTTPException(status_code=403,detail="Local owner required")
        if not await _exact_body(request,{"confirm":True}):raise HTTPException(status_code=400,detail="Confirm native CLI")
        try:await run_in_threadpool(wb_cli.open_native_tui)
        except wb_cli.WbCliError as exc:raise HTTPException(status_code=400,detail="Official CLI unavailable") from exc
        return {"ok":True}

    @app.post("/api/wb/cli/reference")
    async def wb_cli_native_reference(request: Request):
        from pet_host_routes import _local_origin
        from starlette.concurrency import run_in_threadpool
        import wb_cli,wb_preferences
        if hub is None or _local_origin(request,hub,owner=True) is None:raise HTTPException(status_code=403,detail="Local owner required")
        if request.headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":raise HTTPException(status_code=415,detail="JSON required")
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>160:raise HTTPException(status_code=413,detail="Too large")
            raw.extend(chunk)
        try:
            j=json.loads(raw,object_pairs_hook=wb_preferences._unique)
            if type(j) is not dict or set(j)!={"topic"} or type(j["topic"]) is not str or j["topic"] not in wb_preferences.TOPICS:raise ValueError()
            rendered=await run_in_threadpool(wb_cli.official_reference,j["topic"])
        except (ValueError,UnicodeError,wb_cli.WbCliError):raise HTTPException(status_code=400,detail="Unavailable CLI reference")
        return {"ok":True,"topic":j["topic"],"reference":rendered}

    @app.get("/api/wb/cli/providers")
    def wb_cli_providers(request: Request):
        from pet_host_routes import _local_origin
        if hub is None or _local_origin(request,hub,owner=False) is None:
            raise HTTPException(status_code=403,detail="Local Hub required")
        import wb_profile_models
        try:return {"ok":True,"providers":wb_profile_models.models()}
        except (OSError,ValueError):raise HTTPException(status_code=409,detail="Invalid Hub model inventory")

    @app.post("/api/wb/cli/providers")
    async def wb_cli_save_provider(request: Request):
        from pet_host_routes import _local_origin
        import wb_preferences,wb_profile_models
        from starlette.concurrency import run_in_threadpool
        if hub is None or _local_origin(request,hub,owner=True) is None:
            raise HTTPException(status_code=403,detail="Local owner required")
        if request.headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":
            raise HTTPException(status_code=415,detail="JSON required")
        try:
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>5000:raise HTTPException(status_code=413,detail="Too large")
                raw.extend(chunk)
            body=json.loads(raw,object_pairs_hook=wb_preferences._unique)
            rows=await run_in_threadpool(wb_profile_models.save,body)
        except (ValueError,UnicodeError,TypeError) as exc:
            raise HTTPException(status_code=400,detail="Invalid model, protocol, key variable or endpoint") from exc
        return {"ok":True,"providers":rows}

    @app.get("/api/wb/cli/preferences")
    def wb_cli_preferences(request: Request):
        """Expose only Hub-owned preferences; never the user's global/secret CLI config."""
        from pet_host_routes import _local_origin
        if hub is None or _local_origin(request,hub,owner=False) is None:
            raise HTTPException(status_code=403,detail="Local Hub required")
        import wb_preferences
        return {"ok":True,**wb_preferences.describe()}

    @app.post("/api/wb/cli/preferences")
    async def wb_cli_save_preferences(request: Request):
        from pet_host_routes import _local_origin
        from starlette.concurrency import run_in_threadpool
        import wb_preferences
        if hub is None or _local_origin(request,hub,owner=True) is None:
            raise HTTPException(status_code=403,detail="Local owner required")
        if request.headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":
            raise HTTPException(status_code=415,detail="JSON required")
        try:
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>18000:raise HTTPException(status_code=413,detail="Too large")
                raw.extend(chunk)
            body=json.loads(raw,object_pairs_hook=wb_preferences._unique)
            if type(body) is not dict or set(body)!={"values"}:raise ValueError("Expected preference changes")
            saved=await run_in_threadpool(wb_preferences.update,body["values"])
        except (ValueError,UnicodeError) as exc:
            raise HTTPException(status_code=400,detail="Invalid CLI preference values") from exc
        return {"ok":True,"values":saved}

    @app.get("/api/wb/cli/status")
    def wb_cli_status(refresh: int = 0):
        return {"ok": True, **_cli(False), "login": _login_state()}

    @app.post("/api/wb/cli/catalog")
    def wb_cli_catalog():
        """Local owner explicitly requests public model IDs. No generation, auth or login browser."""
        import wb_cli
        return {"ok":True,"catalog":wb_cli.catalog_refresh()}

    @app.post("/api/wb/cli/check")
    def wb_cli_check():
        return {"ok": True, **_cli(True), "login": _login_state()}

    @app.post("/api/wb/gateway/check")
    def wb_gateway_check():
        import wb_llm
        state = wb_llm.status(hub, verify=True)
        _gw_cache.update({"at": time.time(), "data": dict(state)})
        return {"ok": True, **state}

    @app.post("/api/wb/cli/open")
    def wb_cli_open():
        """Local owner opens the official interactive CLI. No task, address or arguments are accepted."""
        try:
            import wb_cli
            wb_cli.open_login_console()
        except wb_cli.WbCliError as exc:
            raise HTTPException(status_code=400, detail=str(exc)[:180])
        return {"ok":True}

    @app.post("/api/wb/cli/select")
    def wb_cli_select():
        """Explicit owner gesture in Home. Official SDK decides whether interactive sign-in is needed."""
        import wb_cli
        return {"ok":True,**wb_cli.selection_login()}

    @app.post("/api/wb/cli/login")
    def wb_cli_login():
        """Hand off only to the official first-party interactive client."""
        try:
            import wb_cli
            state = wb_cli.login_start()
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"ok": True, **state}

    @app.post("/api/wb/cli/logout")
    async def wb_cli_logout(request: Request):
        """Explicit local owner sign-out, no credentials, paths, arguments or URLs accepted."""
        from pet_host_routes import _local_origin, _exact_body
        from starlette.concurrency import run_in_threadpool
        if hub is None or _local_origin(request,hub,owner=True) is None:
            raise HTTPException(status_code=403,detail="Local owner required")
        if not await _exact_body(request,{"confirm":True}):
            raise HTTPException(status_code=400,detail="Confirm sign-out")
        import wb_cli
        return await run_in_threadpool(wb_cli.logout_selected)

    @app.post("/api/wb/cli/login/cancel")
    def wb_cli_login_cancel():
        try:
            import wb_cli
            return {"ok": True, **wb_cli.login_cancel()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/wb/cli/install")
    def wb_cli_install():
        try:
            import wb_cli
            return {"ok": True, **wb_cli.install_public()}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
