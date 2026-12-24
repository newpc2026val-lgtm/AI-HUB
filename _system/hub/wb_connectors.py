# -*- coding: utf-8 -*-
"""Конектори WorkBuddy — **без доступу до токенів**.

Офіційні конектори — це MCP-сервери WorkBuddy. Hub не підставляє свої заголовки
й не читає файли входу: підключення (OAuth) і роботу з конекторами виконує
сам WorkBuddy (`workbuddy-ai://connectors`) або офіційний CLI
(`codebuddy mcp add-json --scope user`), який зберігає авторизацію у своєму
конфігу. Hub показує каталог і вміє відкрити потрібний екран.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import wb_billing

_lock_state = None
_ID_RX = re.compile(r"^[a-z0-9][a-z0-9._-]{0,60}$")


def _root(base):
    return Path(base) / "connectors-marketplace-sources" / "workbuddy-connector-plugins-official" / "connectors"


def _plugin_meta(d):
    name, desc = d.name, ""
    try:
        pj = json.loads((d / ".codebuddy-plugin" / "plugin.json").read_text(encoding="utf-8"))
        ext = ((pj.get("extensions") or {}).get("ai.workbuddy") or {})
        disp = ext.get("display") or {}
        name = disp.get("name_en") or disp.get("name") or name
        desc = disp.get("description_en") or disp.get("description_zh") or ""
    except (OSError, ValueError):
        pass
    return name, desc


def cli_oauth_ok(base, cid):
    """Чи може CLI підключити конектор сам (OAuth у провайдера).

    Конектори на шлюзі WorkBuddy (`mcp-gateway.workbuddy.ai`, `mcp-proxy`) авторизуються
    на боці застосунку, CLI їх не підключає (перевірено: «Failed to reconnect»).
    """
    url = str(((servers(base) or {}).get(cid) or {}).get("url") or "")
    return direct_oauth_url(url)

def direct_oauth_url(url):
    """Only independently advertised international provider endpoints, never WB private proxy routes."""
    if not isinstance(url,str):return False
    import urllib.parse,ipaddress
    try:
        p=urllib.parse.urlsplit(url);host=(p.hostname or "").lower().rstrip(".")
        if p.scheme!="https" or not host or p.username or p.password or p.query or p.fragment:return False
        if host=="localhost" or host.endswith((".local",".internal",".localhost")) or "." not in host:return False
        try:
            ipaddress.ip_address(host)
            return False
        except ValueError:pass
        if host=="workbuddy.ai" or host.endswith(".workbuddy.ai") or host=="codebuddy.ai" or host.endswith(".codebuddy.ai") or host.endswith(".woa.com") or "/mcp-proxy/" in p.path.lower():return False
        return p.port in (None,443)
    except ValueError:return False


def servers(base):
    """id → {url, name, desc} для конекторів, які працюють через хмару WorkBuddy."""
    import urllib.parse
    out = {}
    if base is None: return out
    root = _root(base)
    if root.resolve()!=root: return out
    try:
        dirs = sorted(d for d in root.iterdir() if d.is_dir())
    except OSError:
        return out
    for d in dirs:
        try:
            src=d/"mcp.json"
            if not _ID_RX.fullmatch(d.name) or src.resolve()!=src or not src.is_file() or src.stat().st_nlink!=1 or src.stat().st_size>2_000_000: continue
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for srv in (data.get("mcpServers") or {}).values():
            url = srv.get("url") if isinstance(srv, dict) else None
            # беремо всі HTTP-конектори: і шлюзові WorkBuddy, і власні OAuth-сервери провайдерів
            if isinstance(url, str) and url.startswith("https://"):
                try:
                    u=urllib.parse.urlsplit(url)
                    if not u.hostname or u.username or u.password or u.query or u.fragment: continue
                except ValueError: continue
                name, desc = _plugin_meta(d)
                out[d.name] = {"url": url, "name": name, "desc": desc}
                break
    return out


def open_workbuddy_connectors():
    """Відкрити WorkBuddy (застосунок) на екрані конекторів.

    Спершу офіційний deep link; якщо він не спрацював або застосунок не запущений —
    запускаємо WorkBuddy звичайним чином (далі: Налаштування → Конектори).
    """
    if os.name != "nt":
        raise wb_billing.BillingError("Доступно лише у Windows")
    opened = False
    try:
        os.startfile("workbuddy-ai://connectors")
        opened = True
    except OSError:
        pass
    if not opened:
        exe = Path.home() / "AppData" / "Local" / "Programs" / "WorkBuddyAI" / "WorkBuddyAI.exe"
        if exe.is_file():
            try:
                os.startfile(str(exe))
                opened = True
            except OSError:
                pass
    if not opened:
        raise wb_billing.BillingError("Не вдалося відкрити WorkBuddy")
    return True


def _cli():
    import wb_cli
    return wb_cli.locate()


def add_to_cli(cid, base=None):
    """Зареєструвати конектор у конфігу офіційного CLI (авторизацію веде сам CLI)."""
    base = base if base is not None else wb_billing._base()
    if not _ID_RX.fullmatch(str(cid or "")): raise wb_billing.BillingError("Некоректний конектор")
    srv = servers(base).get(cid)
    if not srv:
        raise wb_billing.BillingError("Конектор не знайдено в каталозі")
    if not direct_oauth_url(srv.get("url")):
        raise wb_billing.BillingError("Цей конектор авторизується тільки через офіційну програму WorkBuddy.")

    cli = _cli()
    if not cli:
        raise wb_billing.BillingError("CLI CodeBuddy не знайдено")
    import wb_cli
    spec = json.dumps({"type": "http", "url": srv["url"]})
    out, err = wb_cli._run(cli, ["mcp", "add-json", cid, spec, "--scope", "user"], timeout=90)
    text = (out or err or "").strip()
    if "Added" not in text:
        raise wb_billing.BillingError("Офіційний CLI не підтвердив реєстрацію конектора.")
    set_enabled([*enabled(), cid])
    return {"ok": True, "message": "Додано в офіційний CLI", "health": "unknown", "name": srv.get("name") or cid}


def remove_from_cli(cid):
    cli = _cli()
    if not cli:
        raise wb_billing.BillingError("CLI CodeBuddy не знайдено")
    import wb_cli
    if not _ID_RX.fullmatch(str(cid or "")) or cid not in enabled(): raise wb_billing.BillingError("Конектор не був доданий цим Hub.")
    out, err = wb_cli._run(cli, ["mcp", "remove", cid, "--scope", "user"], timeout=90)
    if not re.search(r"\bremoved\b", out or "", re.I):
        raise wb_billing.BillingError("CLI не підтвердив вилучення конектора")
    set_enabled(x for x in enabled() if x != cid)
    return {"ok": True, "message": "Вилучено з CLI"}


def cli_listed():
    # Only entries this Hub explicitly registered. Never parse the vendor profile.
    return set(enabled())


def _state_path():
    return Path(__file__).resolve().parent.parent / "data" / "wbcli" / "connectors.json"


_enabled = None


def enabled():
    global _enabled
    if _enabled is not None:
        return list(_enabled)
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        ids = [x for x in (data.get("enabled") or []) if isinstance(x, str) and _ID_RX.match(x)]
    except (OSError, ValueError):
        ids = []
    _enabled = ids
    return list(ids)


def set_enabled(ids):
    global _enabled
    clean = sorted({x for x in (ids or []) if isinstance(x, str) and _ID_RX.match(x)})
    _enabled = clean
    try:
        p = _state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"enabled": clean}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return clean


# Connection approval and all login credentials stay in the first-party client.
def auth_state():
    return {"state": "idle", "id": "", "url": "", "error": "", "step": "", "expires_in": 0}

def open_console_connect(cid):
    if not _ID_RX.fullmatch(str(cid or "")):
        raise wb_billing.BillingError("Некоректний конектор")
    open_workbuddy_connectors()
    return ""

def auth_start(cid):
    if not _ID_RX.fullmatch(str(cid or "")):
        raise wb_billing.BillingError("Некоректний конектор")
    base = wb_billing._base()
    if base is not None and cli_oauth_ok(base, cid):
        if cid not in enabled():
            raise wb_billing.BillingError("Спочатку зареєструйте цей конектор у CLI.")
        import wb_cli
        wb_cli.open_login_console()
        return {"ok": True, "state": "cli", "next": "/mcp"}
    open_workbuddy_connectors()
    return {"ok": True, "state": "workbuddy"}
