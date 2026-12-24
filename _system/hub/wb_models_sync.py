# -*- coding: utf-8 -*-
"""Register Hub-owned approved gateway models for an explicit official CLI request.
Only Hub-marked entries may be replaced. Foreign entries and options stay unchanged.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

MARK = "hub"


def path():
    return Path(os.path.expanduser("~/.codebuddy/models.json"))


def _read():
    p = path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"models": []}
    except (OSError, ValueError) as e:
        raise ValueError("Не змінено конфігурацію CLI: файл неможливо безпечно прочитати") from e
    if not isinstance(data, dict) or not isinstance(data.get("models", []), list):
        raise ValueError("Формат конфігурації CLI не розпізнано")
    return data


def _entry(model_id, name, url, key, context=200000, output=32000, images=False):
    return {"id": model_id, "name": name or model_id, "url": url, "apiKey": key,
            "maxInputTokens": int(context or 200000), "maxOutputTokens": int(output or 32000),
            "supportsToolCall": True, "supportsImages": bool(images), "hub": MARK}


def sync(engine):
    """Записати моделі шлюзу в models.json CLI. Повертає {"written": n, "url": …}."""
    port = int((engine.SERVER or {}).get("port") or 0)
    token = engine.local_token() if hasattr(engine, "local_token") else ""
    if not port or not token:
        return {"written": 0, "url": "", "error": "шлюз не запущено"}
    base = "http://127.0.0.1:%d/v1" % port
    p = path()
    import tempfile
    if p.resolve() != p or any(t.exists() and t.is_symlink() for t in (p,*p.parents)):
        return {"written": 0, "error": "Посилання на сторонній файл: конфігурацію не змінено"}
    if p.exists() and (not p.is_file() or p.stat().st_nlink != 1): return {"written": 0, "error": "Файл не змінено"}
    before = p.read_bytes() if p.exists() else None
    cur = _read()
    prev = cur.get("models", [])
    ours_before = [m for m in prev if isinstance(m,dict) and m.get("hub")==MARK]
    oldids = {m.get("id") for m in ours_before if isinstance(m.get("id"),str)}
    foreign = [m for m in prev if not isinstance(m,dict) or m.get("hub")!=MARK]
    occupied = {m["id"] for m in foreign if isinstance(m,dict) and isinstance(m.get("id"),str)}
    ours = []
    for d in getattr(engine, "MODEL_DEFS", []) or []:
        mid = str(d.get("id") or "")
        if not mid or mid.endswith("-vibe") or "custom-local:" + mid in occupied:
            continue
        ours.append(_entry("custom-local:" + mid, d.get("name"), base, token,
                           d.get("context") or d.get("max_input") or 200000,
                           d.get("max_output") or 32000, d.get("images")))
    payload = {**cur, "models": foreign + ours}
    available = cur.get("availableModels", [])
    if not isinstance(available, list): return {"written":0,"error":"Нерозпізнане поле availableModels; файл не змінено"}
    add_ids = [m["id"] for m in ours]
    payload["availableModels"] = [x for x in available if not isinstance(x,str) or x not in oldids]
    payload["availableModels"].extend(x for x in add_ids if x not in payload["availableModels"])
    if payload == cur: return {"written":0,"total":len(payload["models"]),"url":base,"registered":add_ids}
    tmp = None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=p.parent,prefix=".hub-models-",suffix=".tmp",delete=False) as f:
            tmp = Path(f.name)
            json.dump(payload,f,ensure_ascii=False,indent=1)
            f.flush(); os.fsync(f.fileno())
        if (p.read_bytes() if p.exists() else None) != before: raise OSError("Адресат змінився; повторіть дію")
        if before is None: os.rename(tmp,p)
        else: os.replace(tmp,p)
        tmp = None
    except (OSError,ValueError):
        return {"written":0,"url":base,"error":"Конфігурацію CLI не змінено"}
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)
    return {"written":len(ours),"url":base,"total":len(payload["models"]),"registered":add_ids}


# Project-level override documented by CodeBuddy. The browser cannot supply a path,
# environment, endpoint, token or model metadata. The genuine provider key stays inside Ember.
from contextlib import contextmanager
import tempfile

import threading
import uuid

_requests = {}
_request_lock = threading.Lock()
CLI_ALIAS_PREFIX = "hub-byok--"


def require_scoped_cli(cli):
    """Never send a custom prompt to a CLI that can substitute a native default."""
    try:
        product = Path(cli["product"])
        if not product.is_file() or product.stat().st_size > 3_000_000:
            raise ValueError
        features = json.loads(product.read_text(encoding="utf-8"))["productFeatures"]
        if (features.get("CustomModelsJSON") is not True or features.get("CustomModelIdPrefix") is not True
                or features.get("UseDefaultModelIfCurrentNotInList") is not False):
            raise ValueError
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise ValueError("This CLI cannot guarantee the selected custom route") from exc


def resolve_model(model):
    """Only a currently registered identifier can map to a private API model."""
    name = model.removeprefix("custom-local:")
    if not name.startswith(CLI_ALIAS_PREFIX):
        return name
    with _request_lock:
        if name not in _requests:
            raise ValueError("Unknown or expired local model")
        return _requests[name]["provider_model"]


def observe_request(alias, mid):
    # Called inside the local HTTP handler, after peer, bearer and model validation.
    name = alias.removeprefix("custom-local:")
    with _request_lock:
        receipt = _requests.get(name)
        if receipt is not None and receipt["provider_model"] == mid:
            receipt["seen"] = True


@contextmanager
def request_workspace(engine, raw_id):
    definition = next((d for d in engine.MODEL_DEFS if d["id"] == raw_id), None)
    port = int(engine.SERVER.get("port") or 0)
    if not definition or not engine.available_model(raw_id) or not 1 <= port <= 65535 or not engine.SERVER.get("obj"):
        raise ValueError("Unavailable local gateway")
    local_key = engine.local_token()
    if not isinstance(local_key, str) or not local_key:
        raise ValueError("No local gateway credential")
    with tempfile.TemporaryDirectory(prefix="hub-wbrequest-") as tmp:
        root = Path(tmp)
        work = root / "workspace"
        project = work / ".codebuddy"
        project.mkdir(parents=True)
        alias = CLI_ALIAS_PREFIX + uuid.uuid4().hex
        selector = "custom-local:" + alias
        receipt = {"selector":selector, "provider_model":raw_id, "seen":False}
        entry = {"id": selector, "name": "Hub API " + alias, "vendor": "Hub",
                 "url": "http://127.0.0.1:%d/v1/chat/completions" % port,
                 "apiKey": "${HUB_WB_LOOPBACK_KEY}", "maxInputTokens": int(definition.get("context") or 32000),
                 "maxOutputTokens": int(definition.get("max_output") or 8192),
                 "supportsToolCall": False, "supportsImages": False}
        (project/"models.json").write_text(json.dumps({"models":[entry],"availableModels":[selector]}),encoding="utf-8")
        # The first-party client retains its own normal sign-in. Hub never opens, decrypts,
        # copies or changes that account: only this throwaway project overrides the chosen model.
        with _request_lock:
            _requests[alias] = receipt
        try:
            yield str(work), {"HUB_WB_LOOPBACK_KEY": local_key,
                              "DISABLE_TELEMETRY": "1", "DISABLE_AUTOUPDATER": "1",
                              "CODEBUDDY_CODE_ISOLATE_CUSTOM_MODEL_SUBAGENTS": "1"}, receipt
        finally:
            with _request_lock:
                _requests.pop(alias, None)

