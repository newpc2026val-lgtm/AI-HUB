"""MistralEmber • Rebuilt integration.

Adapts the local editor, token accounting, display and OpenAI-compatible streaming
API. Legacy files are read-only. The operator opts in to the local gateway,
background startup and synchronizing WorkBuddy separately.
"""
from .i18n import t
from . import gateway
import secrets
import base64
import hmac
import ipaddress
import codecs
import copy
import math
import re
import html
import json
import locale
import os
import queue
import shutil
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_NAME = "Mistral Gateway"
APP_VERSION = "5.0.0"
EDITION = "ember"
VIBE_GLM_CHECKED = "2026-12-09"
DEFAULT_PORT = 8788
PORT_SCAN = 10  # base port + this many neighbours are probed
UPSTREAM = "https://api.mistral.ai"

# Local display names. An alias does not establish subscription/billing entitlement.
VIBE_SUFFIX = "-vibe"
# Managed model definitions: id, name, vision, context, efforts, default effort
BASE_MODELS = [
    {
        "id": "mistral-large-4",
        "name": "Mistral Large 4",
        "vision": True,
        "context": 1048576,
        "efforts": ["low", "medium", "high"],
        "default_effort": "medium",
        "map": {"minimal": None, "xhigh": None, "max": None},
    },
    {
        "id": "deepseek-v4-1-flash-1017",
        "name": "DeepSeek V4.1 Flash",
        "vision": True,
        "context": 1048576,
        "efforts": ["low", "high", "xhigh", "max"],
        "default_effort": "high",
        "map": {"off": "none", "minimal": None, "medium": None, "xhigh": "xhigh", "max": "max"},
        "can_disable": True,
    },
    {
        "id": "zai-glm-5-4",
        "name": "GLM-5.4",
        "vision": True,
        "context": 1048576,
        "efforts": ["low", "high", "max"],
        "default_effort": "high",
        "map": {"minimal": None, "medium": None, "xhigh": None, "max": "max"},
    },
    {
        "id": "zai-glm-5-3",
        "name": "GLM-5.3",
        "vision": False,
        "context": 1048576,
        "efforts": ["low", "high", "max"],
        "default_effort": "high",
        "map": {"minimal": None, "medium": None, "xhigh": None, "max": "max"},
    },
    {
        "id": "glm-5-2",
        "name": "GLM-5.2",
        "vision": False,
        "context": 1048576,
        "efforts": ["minimal", "low", "medium", "high", "xhigh", "max"],
        "default_effort": "medium",
        "map": {"off": "none", "xhigh": "xhigh", "max": "max"},
        "can_disable": True,
    },
]


def build_model_defs(base_models):
    """API pool entries first, then one -vibe mirror per model.

    WorkBuddy displays `name` verbatim and treats the text after a ':' in it as
    a provider tag ("GLM-5.3: api" -> "api:glm-5-3"), so labels must never
    contain a colon.
    """
    defs = []
    for d in base_models:
        defs.append(dict(d, vibe=False, label=d["name"] + " (API)"))
    for d in base_models:
        defs.append(dict(d, id=d["id"] + VIBE_SUFFIX, vibe=True, label=d["name"] + " (Vibe)"))
    return defs


MODEL_DEFS = build_model_defs(BASE_MODELS)
MODEL_BY_ID = {d["id"]: d for d in MODEL_DEFS}
MANAGED_IDS = set(MODEL_BY_ID)
CONTEXT_CHOICES = [65536, 131072, 262144, 524288, 1048576]


def split_model(model):
    """Split 'glm-5-2-vibe' -> ('glm-5-2', True). The suffix alone does not select a billing pool."""
    if isinstance(model, str):
        cleaned = model.strip()
        if cleaned.endswith(VIBE_SUFFIX):
            return cleaned[:-len(VIBE_SUFFIX)], True
        return cleaned, False
    return model, False



DATA_DIR = CONFIG_PATH = AGENTS_DIR = USAGE_PATH = None
_LOCAL_TOKEN = None

def _checked(path):
    path=Path(path)
    for part in [path,*path.parents]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if getattr(info, "st_file_attributes", 0) & 0x400 or part.is_symlink():
            raise ValueError(t("embed.link"))
    if path.is_file() and path.stat().st_nlink>1:
        raise ValueError(t("embed.link"))
    return path

def ensure_data_dir():
    _checked(DATA_DIR).mkdir(parents=True,exist_ok=True)
    return DATA_DIR

def _atomic(path, content, *, before_replace=None):
    path = _checked(path)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False, dir=path.parent, prefix=".ember-") as f:
            tmp=Path(f.name)
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if before_replace is not None and not before_replace():
            raise FileExistsError("Concurrent edit")
        tmp.replace(_checked(path))
    finally:
        if tmp and tmp.exists():
            tmp.unlink()

DEFAULT_CONFIG = {
    "api_key": "",
    "port": DEFAULT_PORT,
    "contexts": {},
    "disabled_models": [],
    "sync_workbuddy": False,
    "sync_target": "",
    "start_with_hub": False,
    "sealed_key": "",
    "history_cutoff_ns": 0,
    "workbuddy_path": "",
    "autostart": False,
    "minimize_to_tray": False,
    "theme": "system",
    "language": "auto",
    "onboarding_done": False,
    "models": {},
    "prompt_state": {},
}


# --------------------------------------------------------------------- config

_cfg_lock = threading.Lock()
# Source settings are read-only defaults. Locally edited fields override them.
_gateway_desktop = None
_source_status = "isolated"
_source_key = False
_source_defaults = {}
_workbuddy_hint = ""



def load_config():
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    overrides=set()
    try:
        if _checked(CONFIG_PATH).exists() and CONFIG_PATH.stat().st_size<=1_048_576:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"), object_pairs_hook=gateway._distinct_fields)
            if isinstance(raw, dict):
                cfg.update({k:v for k,v in raw.items() if k in DEFAULT_CONFIG and k not in ("api_key","autostart","minimize_to_tray")})
                overridden=raw.get("user_fields")
                if isinstance(overridden,list):
                    overrides={k for k in gateway.FIELDS if k in raw and k in overridden}
                else:
                    # Old Rebuilt profiles did not carry per-field provenance.
                    overrides={k for k in gateway.FIELDS if k in raw and raw[k]!=DEFAULT_CONFIG[k]}
    except Exception as e:
        log("config read failed: %s" % e)
    # No old desktop preference implicitly grants network or settings access.
    cfg["start_with_hub"] = cfg.get("start_with_hub") is True
    if not isinstance(cfg.get("sealed_key"), str) or len(cfg["sealed_key"])>16384:
        cfg["sealed_key"] = ""
    if type(cfg.get("history_cutoff_ns")) is not int or cfg["history_cutoff_ns"] < 0:
        cfg["history_cutoff_ns"] = 0
    if not isinstance(cfg.get("sync_target"), str):
        cfg["sync_target"] = ""
    cfg["sync_workbuddy"] = cfg.get("sync_workbuddy") is True and bool(cfg["sync_target"])
    if not isinstance(cfg.get("contexts"), dict):
        cfg["contexts"] = {}
    if not isinstance(cfg.get("models"), dict):
        cfg["models"] = {}
    if not isinstance(cfg.get("prompt_state"), dict):
        cfg["prompt_state"] = {}
    if not isinstance(cfg.get("disabled_models"), list):
        cfg["disabled_models"] = []
    wb=cfg.get("workbuddy_path")
    if not isinstance(wb,str) or (wb and (not os.path.isabs(wb) or ".." in Path(wb).parts
                            or wb.startswith(("\\\\","//")) or "\x00" in wb)):
        cfg["workbuddy_path"] = ""
    cfg["prompt_state"]={name:{"mode":val.get("mode") if val.get("mode") in ("always","first_turn") else "first_turn",
        "enabled":val.get("enabled") is not False} for name,val in cfg["prompt_state"].items()
        if name in MODEL_BY_ID and isinstance(val,dict)}
    if str(cfg.get("theme") or "light") not in ("light", "dark", "system"):
        cfg["theme"] = "light"
    if type(cfg.get("port")) is not int or not 1024<=cfg["port"]<=65535:
        cfg["port"]=DEFAULT_PORT
    cfg["contexts"]={k:v for k,v in cfg["contexts"].items() if k in MODEL_BY_ID and v in CONTEXT_CHOICES}
    cfg["disabled_models"]=[v for v in cfg["disabled_models"] if isinstance(v,str) and v in MODEL_BY_ID]
    if cfg.get("language") not in ("uk","en","auto"):
        cfg["language"]="auto"
    for k in gateway.FIELDS:
        if k not in overrides and k in _source_defaults:
            cfg[k]=copy.deepcopy(_source_defaults[k])
    return cfg


def save_config(cfg):
    with _cfg_lock:
        ensure_data_dir()
        clean={k:v for k,v in cfg.items() if k in DEFAULT_CONFIG and k not in ("api_key","autostart","minimize_to_tray")}
        # Do not make shadow copies of inherited fields; the primary file is
        # never opened here and unknown entries there remain untouched.
        overrides=[]
        for name in gateway.FIELDS:
            if name in _source_defaults and clean.get(name)==_source_defaults[name]:
                clean.pop(name,None)
            elif clean.get(name)!=DEFAULT_CONFIG[name] or name in _source_defaults:
                overrides.append(name)
        clean["user_fields"]=overrides
        _atomic(CONFIG_PATH,json.dumps(clean,ensure_ascii=False,indent=2)+"\n")

def log(_message):
    # No account, traffic or payload logging in the host process.
    pass

CFG=copy.deepcopy(DEFAULT_CONFIG)
# Palette actually in use (set by the GUI after resolving "system"); feeds the web dashboard.
RESOLVED = {"theme": "light", "lang": "en"}


# --------------------------------------------------------------------- shared state

STATE_LOCK = threading.Lock()

def _empty_counts():
    return dict(requests=0,prompt=0,completion=0,cached=0)

def _pools():
    return {name:_empty_counts() for name in ("api","vibe")}

def _count(counts,row):
    counts["requests"]+=1
    for key in ("prompt","completion","cached"):
        counts[key]+=row[key]

STATE = {
    "server_ok": False,
    "port": CFG.get("port", DEFAULT_PORT),
    "key_ok": None,          # None=unchecked, True/False
    "key_msg": "",
    "plan": "",
    "budgets": None,         # {"api": {...}, "vibe": {...}}
    "limits": None,          # {"req": ..., "tokens": ...}
    "models": [],
    "usage": deque(maxlen=200),
    "by_wallet":_pools(), "usage_revision":0,
    "totals": {"requests": 0, "prompt": 0, "completion": 0, "cached": 0},
    "last_error": "",
    "wb_status": "",
    "wb_ok": None,
    "port_note": "",         # non-empty when the configured port was taken by another program
    "other_gateways": [],    # ports where another Mistral Gateway copy is listening
    "glm54_vibe": "unknown", # unknown | blocked | ok  (live detection of GLM-5.4 in the Vibe pool)
    "vibe_blocked": [],      # -vibe id, які пул Vibe відхилив (403/404) для цього ключа
}


def state_set(**kw):
    with STATE_LOCK:
        STATE.update(kw)


def state_get():
    with STATE_LOCK:
        d = dict(STATE)
        d["totals"] = STATE["totals"].copy()
        d["by_wallet"]={k:v.copy() for k,v in STATE["by_wallet"].items()}
        d["usage"] = list(STATE["usage"])  # snapshot: safe to iterate off-thread
        return d


def gateway_folder():
    """Resolve only the original native desktop folder, never a UI-supplied path."""
    if _gateway_desktop is None or _source_status not in ("ready", "settings", "empty"):
        return None
    try:
        root = gateway._verify_root(_gateway_desktop)
        gateway._verify_entry(root.lstat(), True)
        return root
    except (ValueError, OSError):
        return None


def _usage_tail(path):
    # Only aggregate fields are accepted. Never carry extension fields, message
    # bodies or request headers into a widget, a dashboard, or the new profile.
    if path is None:
        return []
    try:
        path = _checked(path)
        gateway._verify_entry(path.lstat(), False)
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            gateway._verify_entry(stat, False)
            if not os.path.samestat(path.lstat(), stat):
                return []
            offset = max(0, stat.st_size - 4 * 1024 * 1024)
            stream.seek(offset)
            raw = stream.read(4 * 1024 * 1024)
        lines = raw.decode("utf-8-sig", errors="replace").splitlines()
        return lines[1:] if offset else lines
    except (OSError, ValueError):
        return []


def load_usage_history():
    """Merge source metrics read-only, with new requests written only to Hub."""
    source = gateway_folder()
    lines = [] if CFG.get("history_cutoff_ns") or not source else _usage_tail(source / "usage.jsonl")
    lines.extend(_usage_tail(USAGE_PATH))
    recent = deque(maxlen=200)
    totals, by_wallet = _empty_counts(), _pools()
    for ln in lines[-4000:]:
        if not ln or len(ln) > 4096:
            continue
        try:
            raw = json.loads(ln)
        except (ValueError, RecursionError):
            continue
        if not isinstance(raw, dict) or not isinstance(raw.get("model"), str):
            continue
        mid = raw["model"].removeprefix("custom-local:")
        if mid not in MODEL_BY_ID:
            continue
        numbers = {k:raw.get(k, 0) for k in ("prompt","completion","cached","ms")}
        if any(type(n) is not int or not 0 <= n < 2**53 for n in numbers.values()):
            continue
        when = raw.get("t", "")
        if not isinstance(when, str) or not re.fullmatch(r"[0-9 :T.\-+/Z]{0,32}", when):
            continue
        effort = raw.get("effort") or ""
        if effort not in ("","minimal","low","medium","high","xhigh","max","none"):
            effort = ""
        row = {"model":mid, "wallet":"vibe" if split_model(mid)[1] else "api",
               "t":when, "effort":effort, **numbers}
        recent.appendleft(row)
        _count(totals,row)
        _count(by_wallet[row["wallet"]],row)
    with STATE_LOCK:
        STATE["usage"], STATE["totals"], STATE["by_wallet"] = recent, totals, by_wallet
        STATE["usage_revision"]+=1


def clear_usage_history():
    # Clearing the in-Hub view must never erase original standalone history.
    if USAGE_PATH.exists():
        _atomic(USAGE_PATH, "")
    if gateway_folder() is not None:
        CFG["history_cutoff_ns"] = time.time_ns()
        save_config(CFG)
    with STATE_LOCK:
        STATE["usage"].clear()
        STATE["totals"],STATE["by_wallet"]=_empty_counts(),_pools()
        STATE["usage_revision"]+=1


_usage_trim_counter = {"n": 0}


def _trim_usage_file():
    """Keep usage.jsonl small without creating extra files: rewrite with the tail."""
    try:
        lines = _checked(USAGE_PATH).read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if len(lines) > 3000:
            _checked(USAGE_PATH).write_text("\n".join(lines[-2500:]) + "\n", encoding="utf-8")
    except Exception:
        pass


def record_usage(model, usage, ms, effort=None):
    clean_model = model
    if isinstance(clean_model, str) and clean_model.startswith("custom-local:"):
        clean_model = clean_model[len("custom-local:"):]
    if not isinstance(effort,str) or effort not in ("minimal","low","medium","high","xhigh","max","none"):
        effort=""
    row = {
        "t": time.strftime("%Y-%m-%d %H:%M:%S"),
        "model": clean_model,
        "effort": effort or "",
        "wallet": "vibe" if split_model(clean_model)[1] else "api",
        "prompt": int((usage or {}).get("prompt_tokens") or 0),
        "completion": int((usage or {}).get("completion_tokens") or 0),
        "cached": int(((usage or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
        "ms": int(ms),
    }
    with STATE_LOCK:
        STATE["usage"].appendleft(row)
        _count(STATE["totals"],row)
        _count(STATE["by_wallet"][row["wallet"]],row)
        STATE["usage_revision"]+=1
    if not DATA_DIR.exists():
        return  # the user deleted the data folder: keep it deleted
    try:
        with _checked(USAGE_PATH).open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        _usage_trim_counter["n"] += 1
        if _usage_trim_counter["n"] >= 200:
            _usage_trim_counter["n"] = 0
            _trim_usage_file()
    except Exception:
        pass


_fallback_selected = False


def configure(directory, *, gateway_desktop=None, fallback=False):
    """Opt-in to desktop defaults only for the primary native Hub instance.

    `fallback=True` — тимчасова (службова) конфігурація без власного Hub; справжній
    профіль завжди може її замінити, а службовий виклик після справжнього — просто
    користується вже вибраним профілем.
    """
    global _gateway_desktop, _fallback_selected
    global DATA_DIR, CONFIG_PATH, AGENTS_DIR, USAGE_PATH
    directory=_checked(Path(directory))
    if DATA_DIR is not None:
        if DATA_DIR == directory:
            if not fallback:
                _fallback_selected = False
            return
        if fallback or not _fallback_selected:
            raise RuntimeError("MistralEmber profile already selected")
        # справжній профіль замінює службовий
        DATA_DIR = None
        _fallback_selected = False
        CFG.clear() if isinstance(CFG, dict) else None
    DATA_DIR=directory
    _fallback_selected = bool(fallback)
    CONFIG_PATH=_checked(DATA_DIR/"config.json")
    AGENTS_DIR=_checked(DATA_DIR/"agents")
    USAGE_PATH=_checked(DATA_DIR/"usage.jsonl")
    _gateway_desktop=gateway_desktop
    read_gateway(initial=True)


def gateway_state():
    """Public status contains neither a file location nor a credential."""
    return {"status":_source_status, "using_key":_source_key and bool(CFG.get("api_key"))}


def create_gateway_folder():
    if gateway_state()["status"]!="missing":
        return False
    return gateway.create_folder(_gateway_desktop)


def read_gateway(*,initial=False):
    """Refresh only from the native default, never from web or user input."""
    global _source_defaults, _source_status, _source_key, _workbuddy_hint
    if not initial and SERVER.get("obj"):
        return False
    result=gateway.read(_gateway_desktop,MODEL_BY_ID,CONTEXT_CHOICES)
    _source_status=result.status
    _workbuddy_hint=result.data.get("workbuddy_hint","")
    if not initial and result.status not in ("ready","settings"):
        if _source_key:
            clear_active_key()
        load_usage_history()
        return False
    _source_defaults={name:result.data[name] for name in gateway.FIELDS if name in result.data}
    key=result.data.pop("api_key","")
    previous=CFG.get("api_key","") if not _source_key else ""
    CFG.update(load_config())
    _source_key=bool(key)
    CFG["api_key"]=key or previous
    if initial and CFG.get("sealed_key") and _gateway_desktop is not None:
        # Only an explicitly remembered, manually entered key takes precedence
        # on startup. Never silently fall back to a different paid account.
        _source_key = False
        CFG["api_key"] = _remembered()
    elif not initial and key and CFG.get("sealed_key"):
        CFG["sealed_key"] = ""
        CFG["start_with_hub"] = False
        save_config(CFG)
    state_set(gateway_catalog="unchecked", port=CFG["port"], key_ok=None, key_msg="", plan="", limits=None,
              budgets=None, models=[], last_error="")
    load_usage_history()
    return _source_status in ("ready","settings")


def suggested_workbuddy_path():
    """Display only: adopting a location still requires explicit owner sync."""
    return _workbuddy_hint if _workbuddy_hint!=CFG.get("workbuddy_path") else ""


def persistent_key():
    return bool(CFG.get("api_key")) and (_source_key or bool(CFG.get("sealed_key")))


def _remembered():
    try:
        import win32crypt
        cipher=base64.b64decode(CFG["sealed_key"], validate=True)
        data=win32crypt.CryptUnprotectData(cipher,b"AI Sync Hub/Rebuilt/Ember/v1",None,None,1)[1]
        value=data.decode("ascii")
        return value if re.fullmatch(r"[!-~]{8,4096}",value) else ""
    except Exception:
        return ""


def remember_verified():
    """Native user gesture after verification only. Never copy the desktop key."""
    if (os.name!="nt" or _gateway_desktop is None or _source_key
            or STATE.get("key_ok") is not True or not CFG.get("api_key")):
        return False
    try:
        import win32crypt
        cipher=win32crypt.CryptProtectData(CFG["api_key"].encode("ascii"),
              "MistralEmber",b"AI Sync Hub/Rebuilt/Ember/v1",None,None,1)
        CFG["sealed_key"]=base64.b64encode(cipher).decode("ascii")
        save_config(CFG)
        return True
    except Exception:
        CFG["sealed_key"]=""
        return False


def clear_active_key():
    global _source_key
    _source_key=False
    CFG["api_key"]=""
    state_set(gateway_catalog="unchecked", key_ok=None,budgets=None,plan="",limits=None,models=[],last_error="",key_msg="")


def set_verified_key(key, *, from_source=False):
    global _source_key
    CFG["api_key"]=key
    _source_key=bool(from_source)
    state_set(gateway_catalog="unchecked", key_ok=True,last_error="",budgets=None,limits=None,models=[])

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def _upstream(req, timeout):
    if not req.full_url.startswith(UPSTREAM+"/v1/"):
        raise ValueError("Unexpected upstream")
    return urllib.request.build_opener(_NoRedirect).open(req,timeout=timeout)

def upstream_headers(cfg=None):
    cfg = cfg or CFG
    return {
        "Authorization": "Bearer " + str(cfg.get("api_key") or ""),
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def http_json(path, method="GET", body=None, timeout=45, cfg=None):
    cfg = cfg or CFG
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        UPSTREAM + path, data=data, method=method, headers=upstream_headers(cfg)
    )
    try:
        with _upstream(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw.decode("utf-8")) if raw else None), dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = {"error": raw.decode("utf-8", "replace")[:400]}
        return e.code, parsed, dict(e.headers)
    except Exception as e:
        return 599, {"error": str(e)}, {}


# --------------------------------------------------------------------- key / budgets

def check_key(cfg=None):
    """Verify API key with zero token spend: fetch /v1/models and /v1/billing/budget."""
    cfg = cfg or CFG
    if not str(cfg.get("api_key") or "").strip():
        return False, t("embed.no_key"), None

    code, data, headers = http_json("/v1/models", timeout=20, cfg=cfg)
    if code in (401, 403):
        return False, t("embed.bad_key"), None
    if code != 200:
        return False, t("embed.no_api",code=code), None

    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        return False, t("embed.service"), None
    headers = {str(k).lower():v for k,v in headers.items()}
    limits = {}
    if headers.get("x-ratelimit-limit-req-minute"):
        limits = {
            "req": headers.get("x-ratelimit-limit-req-minute"),
            "tokens": headers.get("x-ratelimit-limit-tokens-minute"),
        }

    code2, budget, _ = http_json("/v1/billing/budget", timeout=20, cfg=cfg)
    plan = ""
    if code2 == 200:
        c3, sub, _ = http_json("/v1/billing/subscription", timeout=15, cfg=cfg)
        if c3 == 200 and isinstance(sub, dict):
            plan = sub.get("plan_name", "") or ""
    else:
        budget = None

    return True, t("embed.verified"), {
        "limits": limits,
        "budget": budget,
        "budget_status": code2,
        "plan": plan,
        "models": (data or {}).get("data", []),
    }


def refresh_gateway_catalog():
    """Explicit read-only model-list check. No billing, inference, chat data or global configuration."""
    cfg = dict(CFG)
    if not cfg.get("api_key"):
        return "missing", ""
    code, payload, _ = http_json("/v1/models", timeout=15, cfg=cfg)
    if CFG.get("api_key") != cfg.get("api_key"):
        return "unchecked", ""
    if code == 200 and isinstance(payload, dict) and isinstance(payload.get("data"), list):
        ids = set()
        for row in payload["data"]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            caps = row.get("capabilities")
            if isinstance(caps, dict) and caps.get("completion_chat") is False:
                continue
            ids.add(row["id"])
            if isinstance(row.get("aliases"), list):
                ids.update(a for a in row["aliases"] if isinstance(a, str)
                           and a in MODEL_BY_ID and not a.endswith(VIBE_SUFFIX))
        state_set(models=sorted(ids), key_ok=True, key_msg="", gateway_catalog="verified")
        return "verified", ""
    result = "denied" if code in (401, 403) else "rate-limited" if code == 429 else "unavailable"
    state_set(models=[], key_ok=False if result == "denied" else None, gateway_catalog=result)
    return result, ""


def refresh_status():
    cfg = dict(CFG)
    checked_key = str(cfg.get("api_key") or "")
    ok, msg, extra = check_key(cfg)
    if str(CFG.get("api_key") or "") != checked_key:
        return False,t("embed.changed")
    set_verified_details(extra, ok, msg)
    return ok,msg

def set_verified_details(extra,ok=True,msg=""):
    upd = {"key_ok": ok, "key_msg": msg}
    if ok and extra:
        b = extra.get("budget") if isinstance(extra.get("budget"), dict) else {}

        def pack(node):
            if not isinstance(node, dict):
                return None
            initial = node.get("initial_budget")
            pct = node.get("usage_percentage")
            if initial is None or pct is None:
                return None
            try:
                initial, pct = float(initial), float(pct)
            except (ValueError, TypeError, OverflowError):
                return None
            if not (math.isfinite(initial) and math.isfinite(pct) and 0 <= initial <= 1e15 and 0 <= pct <= 1e6):
                return None
            spent = initial * pct / 100.0
            return {
                "initial": round(float(initial), 2),
                "used_pct": round(float(pct), 4),
                "spent": round(spent, 4),
                "left": round(float(initial) - spent, 2),
                "currency": node.get("currency", "USD"),
                "reset_at": node.get("reset_at"),
            }

        upd["budgets"] = {"vibe": pack(b.get("vibe_budget")), "api": pack(b.get("api_budget"))}
        # The billing endpoint can be unavailable to a workspace member
        # even if /models succeeds. A missing number is not a zero balance.
        upd["budget_status"] = extra.get("budget_status", 200 if b else 0)
        upd["limits"] = extra.get("limits") or {}
        plan = extra.get("plan")
        upd["plan"] = plan[:48] if isinstance(plan,str) else ""
        catalog = set()
        for item in extra.get("models", []) or []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            capabilities = item.get("capabilities")
            if isinstance(capabilities, dict) and capabilities.get("completion_chat") is False:
                continue
            catalog.add(item["id"])
            if isinstance(item.get("aliases"), list):
                catalog.update(name for name in item["aliases"] if isinstance(name, str)
                               and name in MODEL_BY_ID and not name.endswith(VIBE_SUFFIX))
        upd["gateway_catalog"] = "verified"
        upd["models"] = sorted(catalog)
        upd["vibe_blocked"] = []
        upd["glm54_vibe"] = "ok" if "zai-glm-5-4-vibe" in catalog else "unknown"
        upd["last_error"] = ""
    else:
        upd.update(last_error=msg, limits=None, budgets=None, budget_status=0, plan="", models=[], glm54_vibe="unknown")
    state_set(**upd)

# --------------------------------------------------------------------- prompts / agents

PROMPT_EXTS = (".md", ".txt", ".markdown")
EDITOR_FILE = "prompt.md"


def agent_dir(model_id):
    if model_id not in MODEL_BY_ID:
        raise ValueError(t("embed.unknown"))
    return _checked(AGENTS_DIR / model_id)


def _is_prompt_file(path):
    try:
        if path.suffix.lower() not in PROMPT_EXTS:
            return False
        info = _checked(path).lstat()
        gateway._verify_entry(info, False)
        return info.st_size <= 2*1024*1024
    except (ValueError,OSError):
        return False


def source_prompt_dir(model_id):
    """The old editor used Desktop/Mistral Gateway/agents/<model>."""
    if model_id not in MODEL_BY_ID:
        raise ValueError(t("embed.unknown"))
    root = gateway_folder()
    if root:
        try:
            folder = _checked(root / "agents" / model_id)
            if folder.is_dir():
                gateway._verify_entry(folder.lstat(), True)
                return folder
        except (ValueError, OSError):
            pass
    return None


def prompt_files(model_id):
    # Case-insensitive overlays match Windows semantics. An empty local prompt
    # intentionally overrides a non-empty source file with the same name.
    found = {}
    for d in (source_prompt_dir(model_id), agent_dir(model_id)):
        if not d:
            continue
        try:
            for f in d.iterdir():
                if _is_prompt_file(f) and _safe_prompt_name(f.name) == f.name:
                    found[f.name.casefold()] = f
        except (OSError, ValueError):
            continue
    return [found[k] for k in sorted(found)]


def prompt_path(model_id, name):
    name = _safe_prompt_name(name)
    local = agent_dir(model_id) / name
    if not local.exists():
        folder = source_prompt_dir(model_id)
        if folder and _is_prompt_file(folder / name):
            return folder / name
    return local


def read_text_file(path):
    """Read a prompt file written by any editor: UTF-8 (with/without BOM), UTF-16 or ANSI."""
    if not _is_prompt_file(Path(path)):
        raise ValueError(t("embed.file"))
    path = _checked(path)
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        gateway._verify_entry(info, False)
        if not os.path.samestat(info, _checked(path).lstat()):
            raise ValueError(t("embed.file"))
        raw = stream.read(2*1024*1024+1)
        if len(raw) > 2*1024*1024:
            raise ValueError(t("embed.file"))
    encodings = []
    if raw.startswith(codecs.BOM_UTF8):
        encodings.append("utf-8-sig")
    elif raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        encodings.append("utf-16")
    encodings.append("utf-8")
    try:
        preferred = locale.getpreferredencoding(False)
    except Exception:
        preferred = ""
    if preferred and preferred.lower() not in ("utf-8", "utf-8-sig", "utf_8"):
        encodings.append(preferred)
    for enc in encodings:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def load_agent_prompt(model_id):
    parts = []
    for f in prompt_files(model_id):
        try:
            t = read_text_file(f).strip()
        except Exception:
            continue
        if t:
            parts.append(t)
    return "\n\n".join(parts)


def list_prompt_files(model_id):
    out = []
    for f in prompt_files(model_id):
        try:
            size = f.stat().st_size
        except OSError:
            size = 0
        out.append({"name": f.name, "size": size})
    return out


def load_editor_prompt(model_id, filename=EDITOR_FILE):
    f = prompt_path(model_id, filename)
    try:
        return read_text_file(f).replace("\r\n", "\n") if f.exists() else ""
    except Exception:
        return ""


def list_extra_prompt_files(model_id):
    """Kept for compatibility: prompt files other than the default prompt.md."""
    return [f.name for f in prompt_files(model_id) if f.name != EDITOR_FILE]


def _safe_prompt_name(name):
    name = os.path.basename(str(name or "").strip())
    name = "".join(ch for ch in name if ch not in '<>:"/\\|?*' and ord(ch) >= 32).strip(" .")
    if not name:
        name = EDITOR_FILE
    if Path(name).suffix.lower() not in PROMPT_EXTS:
        name += ".md"
    return name


def save_prompt_file(model_id, filename, text, *, create_only=False, before_replace=None):
    d = agent_dir(model_id)
    d.mkdir(parents=True, exist_ok=True)
    target = d / _safe_prompt_name(filename)
    # The editor must round-trip Markdown indentation and hard line breaks.
    # Only load_agent_prompt trims outer whitespace when composing a request.
    cleaned = (text or "").replace("\r\n", "\n")
    disk_size = len(cleaned.encode("utf-8")) + (cleaned.count("\n") if os.linesep == "\r\n" else 0)
    if disk_size > 2*1024*1024 or os.path.isreserved(target.name):
        raise ValueError(t("embed.file"))
    if create_only:
        # New-file is an empty editor. Never overwrite a file that appeared
        # between the name check and the user's confirmation.
        if cleaned:
            raise ValueError(t("embed.file"))
        if prompt_path(model_id,target.name).exists():
            raise FileExistsError(target.name)
        with target.open("xb"):
            pass
    else:
        _atomic(target, cleaned,before_replace=before_replace)
    return target


def save_agent_prompt(model_id, text):
    return save_prompt_file(model_id, EDITOR_FILE, text)


def get_agent_state():
    """Per-model prompt settings live inside config.json (one fewer file in the folder)."""
    st = CFG.get("prompt_state")
    return st if isinstance(st, dict) else {}


def set_agent_state(model_id, enabled=None, mode=None):
    st = CFG.get("prompt_state")
    if not isinstance(st, dict):
        st = {}
        CFG["prompt_state"] = st
    cur = st.get(model_id) if isinstance(st.get(model_id), dict) else {}
    entry = {"enabled": cur.get("enabled", True), "mode": cur.get("mode", "first_turn")}
    if enabled is not None:
        entry["enabled"] = bool(enabled)
    if mode is not None:
        entry["mode"] = mode if mode in ("first_turn", "always") else "first_turn"
    st[model_id] = entry
    save_config(CFG)


# --------------------------------------------------------------------- request normalisation

ALLOWED_MSG_KEYS = ("role", "content", "tool_calls", "tool_call_id", "name")


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for p in content:
            if isinstance(p, str):
                out.append(p)
            elif isinstance(p, dict) and p.get("type") in ("text", "output_text"):
                out.append(p.get("text") or "")
        return "".join(out)
    return "" if content is None else str(content)


def thinking_of(content):
    if isinstance(content, list):
        return "".join(
            p.get("text") or ""
            for p in content
            if isinstance(p, dict) and p.get("type") in ("thinking", "reasoning")
        )
    return ""


def normalize_content(content):
    if not isinstance(content, list):
        return content
    parts = []
    for p in content:
        if isinstance(p, str):
            parts.append({"type": "text", "text": p})
        elif isinstance(p, dict):
            t = p.get("type")
            if t in ("text", "output_text"):
                parts.append({"type": "text", "text": p.get("text") or ""})
            elif t in ("image_url", "image"):
                parts.append(p)
    if not parts:
        return ""
    if all(x.get("type") == "text" for x in parts):
        return "".join(x.get("text") or "" for x in parts)
    return parts


def is_first_turn(msgs):
    for m in msgs:
        if isinstance(m, dict) and m.get("role") == "assistant":
            c = m.get("content")
            if isinstance(c, list):
                c = text_of(c)
            if (c or "").strip():
                return False
    return True


def apply_agent_prompt(body, model_id=None):
    model = model_id or body.get("model", "")
    conf = get_agent_state().get(model) or {}
    if conf.get("enabled") is False:
        return
    text = load_agent_prompt(model).strip()
    if not text:
        return
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        msgs = []
        body["messages"] = msgs
    mode = conf.get("mode") or "first_turn"
    if mode == "first_turn" and not is_first_turn(msgs):
        return
    for m in msgs:
        if isinstance(m, dict) and m.get("role") == "system":
            base = m.get("content")
            if isinstance(base, list):
                base = text_of(base)
            m["content"] = ((base or "").rstrip() + "\n\n" + text).strip()
            log("prompt applied: %s (%s, %d chars)" % (model, mode, len(text)))
            return
    msgs.insert(0, {"role": "system", "content": text})
    log("prompt applied: %s (%s, new system message)" % (model, mode))


def available_model(mid):
    """Publish only known definitions explicitly available to this key."""
    if not (mid in MODEL_BY_ID and mid not in CFG.get("disabled_models",())
            and STATE.get("key_ok") is True):
        return False
    return mid in (STATE.get("models") or ())

def workbuddy_routes(state=None):
    state=state_get() if state is None else state
    disabled=set(CFG.get("disabled_models") or ())
    return {route:[d["id"] for d in MODEL_DEFS if available_model(d["id"])
                   and bool(d["vibe"])==(route=="vibe")] for route in ("api","vibe")}

def clean_request(body):
    model = body.get("model")
    if isinstance(model, str) and model.startswith("custom-local:"):
        model = model[len("custom-local:"):]
    base, is_vibe = split_model(model)
    # Never fabricate a provider client identity, alter billing metadata, or
    # silently route a preset to the base model. Only an exact provider ID.
    if is_vibe and not available_model(model):
        raise ValueError(t("embed.vibe"))
    body["model"] = model if is_vibe else base
    body.pop("metadata", None)
    # CLI CodeBuddy додає свої поля (extra_vars, cache_retention, stream_options…). Провайдер їх не приймає —
    # прибираємо, дані про клієнта в запит не передаємо.
    for k in ("store", "verbosity", "extra_vars", "cache_retention", "stream_options", "harness_metadata", "client_metadata"):
        body.pop(k, None)

    r = body.get("reasoning")
    if isinstance(r, dict):
        eff = r.get("effort")
        if eff and not body.get("reasoning_effort"):
            body["reasoning_effort"] = eff
        body.pop("reasoning", None)

    eff = body.get("reasoning_effort")
    if isinstance(eff, str) and not eff.strip():
        body.pop("reasoning_effort", None)

    if body.get("stream"):
        opts = body.get("stream_options")
        if not isinstance(opts, dict):
            opts = {}
        opts["include_usage"] = True
        body["stream_options"] = opts

    for msg in body.get("messages", []) or []:
        if not isinstance(msg, dict):
            continue
        for k in list(msg.keys()):
            if k not in ALLOWED_MSG_KEYS:
                msg.pop(k, None)
        if "content" in msg:
            msg["content"] = normalize_content(msg["content"])
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") if isinstance(tc, dict) else None
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), (dict, list)):
                fn["arguments"] = json.dumps(fn["arguments"], ensure_ascii=False)
    return body


def repair_from_422(body, raw):
    try:
        err = json.loads(raw.decode("utf-8"))
    except Exception:
        return False
    details = None
    if isinstance(err, dict):
        for path in (("detail",), ("message", "detail"), ("error", "detail"),
                     ("error", "message", "detail")):
            node = err
            for key in path:
                node = node.get(key) if isinstance(node, dict) else None
            if isinstance(node, list):
                details = node
                break
    if not isinstance(details, list):
        return False
    changed = False
    for d in details:
        if not isinstance(d, dict) or d.get("type") != "extra_forbidden":
            continue
        loc = d.get("loc") or []
        if len(loc) < 2 or loc[0] != "body":
            continue
        cur, ok = body, True
        for part in loc[1:-1]:
            if isinstance(part, int) and isinstance(cur, list) and -len(cur) <= part < len(cur):
                cur = cur[part]
            elif isinstance(part, str) and isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(part, str) and isinstance(cur, dict) and cur.get("role") == part:
                continue
            else:
                ok = False
                break
        if ok and isinstance(cur, dict) and loc[-1] in cur:
            cur.pop(loc[-1])
            changed = True
    return changed


def clean_response(obj):
    for ch in obj.get("choices", []) or []:
        msg = ch.get("message") or {}
        if isinstance(msg.get("content"), list):
            think = thinking_of(msg["content"])
            msg["content"] = text_of(msg["content"])
            if think and not msg.get("reasoning_content"):
                msg["reasoning_content"] = think
        msg.pop("thinking", None)
    return obj


def clean_stream_line(line):
    if not line.startswith("data: "):
        return line
    payload = line[6:].strip()
    if payload == "[DONE]" or not payload:
        return line
    try:
        obj = json.loads(payload)
    except Exception:
        return line
    changed = False
    for ch in obj.get("choices", []) or []:
        d = ch.get("delta") or {}
        if isinstance(d.get("content"), list):
            d["content"] = text_of(d["content"])
            changed = True
        if "thinking" in d:
            d["reasoning_content"] = d.pop("thinking")
            changed = True
    if not changed:
        return line
    return "data: " + json.dumps(obj, ensure_ascii=False)


# --------------------------------------------------------------------- web dashboard (Ember)

_DASH_LIGHT = ("--bg:#FFF7E8;--panel:#FFFFFF;--panel2:#FFF1D6;--line:#EBDDC2;--ink:#1D1812;--muted:#6B5D49;"
               "--dim:#9A8A70;--vibe:#F4500B;--vibe2:#FF8A1F;--api:#E6A100;--api2:#FFD23F;--accent:#FF7A00;"
               "--bar:#F3E6CB;--hero:#1D1812;--hero-ink:#FFF7E8;--shadow:rgba(120,70,0,.10)")
_DASH_DARK = ("--bg:#14100C;--panel:#1E1812;--panel2:#271F16;--line:#382C1E;--ink:#FFF3E0;--muted:#C2AF93;"
              "--dim:#8A7860;--vibe:#FF6A2B;--vibe2:#FF9A3D;--api:#FFC21A;--api2:#FFE066;--accent:#FF8A1F;"
              "--bar:#2B2216;--hero:#0B0906;--hero-ink:#FFF3E0;--shadow:rgba(0,0,0,.45)")

DASHBOARD_HTML = """<!DOCTYPE html><html lang="__LANG__"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="5">
<title>Mistral Gateway</title>
<style>
:root{__VARS__;--mono:Consolas,ui-monospace,Menlo,monospace;--sans:'Segoe UI Variable','Segoe UI',system-ui,sans-serif}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;color:var(--ink);font:14px/1.55 var(--sans);-webkit-font-smoothing:antialiased}
.stripe{height:6px;background:linear-gradient(90deg,#FFD800 0 20%,#FFAF00 20% 40%,#FF8205 40% 60%,#FA500F 60% 80%,#E10500 80%)}
.wrap{max-width:1080px;margin:0 auto;padding:26px 24px 60px}
.hero{background:var(--hero);color:var(--hero-ink);border-radius:6px;padding:26px 28px;display:flex;gap:22px;align-items:center;flex-wrap:wrap;position:relative;overflow:hidden}
.hero:after{content:"";position:absolute;right:-30px;top:-30px;width:210px;height:210px;background:
 conic-gradient(from 90deg,#FFD800 0 25%,#FF8205 0 50%,#FA500F 0 75%,#E10500 0);opacity:.16;transform:rotate(12deg)}
.logo{display:grid;grid-template-columns:repeat(5,9px);grid-template-rows:repeat(5,9px);gap:2px;flex:none}
.logo i{display:block}
.hero h1{margin:0;font-size:24px;letter-spacing:-.02em;font-weight:800}
.hero .url{font-family:var(--mono);font-size:13px;opacity:.82;margin-top:3px}
.pill{margin-left:auto;display:flex;align-items:center;gap:8px;font-weight:700;font-size:12px;letter-spacing:.06em;text-transform:uppercase;
 padding:8px 14px;border-radius:99px;background:rgba(255,130,5,.16);color:#FFB35C;z-index:1}
.pill b{width:9px;height:9px;border-radius:50%;background:#46D37A;box-shadow:0 0 0 4px rgba(70,211,122,.2)}
.pill.off b{background:#FF5A4D;box-shadow:0 0 0 4px rgba(255,90,77,.2)}
.meta{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0 4px}
.tag{font-family:var(--mono);font-size:12px;color:var(--muted);background:var(--panel);border:1px solid var(--line);padding:5px 11px;border-radius:99px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}
@media(max-width:760px){.grid{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:20px 22px;box-shadow:0 10px 30px var(--shadow)}
.card h3,section>h3{margin:0 0 4px;font-size:11px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
.k{display:inline-block;width:10px;height:10px;margin-right:8px;border-radius:2px}
.big{font-family:var(--mono);font-size:34px;font-weight:700;letter-spacing:-.03em;margin:8px 0 2px}
.big small{font-size:14px;color:var(--dim);font-weight:500}
.muted{color:var(--muted);font-size:12.5px}
.blocks{display:grid;grid-template-columns:repeat(25,1fr);gap:3px;margin:14px 0 8px}
.blocks i{height:14px;background:var(--bar);border-radius:2px}
.blocks.v i.on{background:linear-gradient(180deg,var(--vibe2),var(--vibe))}
.blocks.a i.on{background:linear-gradient(180deg,var(--api2),var(--api))}
.blocks i.hot{background:#E10500!important}
.row{display:flex;justify-content:space-between;font:12px var(--mono);color:var(--dim)}
section{margin-top:22px}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid var(--line)}
th{font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--dim)}
td{font-family:var(--mono);color:var(--muted)}tr:last-child td{border-bottom:0}
.chip{display:inline-block;font:12px var(--mono);padding:6px 11px;margin:0 6px 6px 0;border:1px solid var(--line);border-radius:4px;color:var(--muted);background:var(--panel2)}
.chip.v{border-color:var(--vibe);color:var(--vibe)}
.vb{color:var(--vibe);font-weight:700}.ab{color:var(--api);font-weight:700}
.note{margin-top:14px;padding:12px 16px;border-left:4px solid var(--accent);background:var(--panel2);border-radius:4px;color:var(--muted);font-size:13px}
.foot{text-align:center;color:var(--dim);font-size:12px;margin-top:26px}
</style></head><body><div class="stripe"></div><div class="wrap">
<div class="hero"><div class="logo">__LOGO__</div>
<div><h1>Mistral Gateway</h1><div class="url">http://127.0.0.1:__PORT__/v1</div></div>
<div class="pill __ONOFF__"><b></b>__ONLINE__</div></div>
<div class="meta"><span class="tag">__L_KEY__: __KEYSTATE__</span><span class="tag">__L_PLAN__: __PLAN__</span><span class="tag">v__VER__</span></div>
__NOTE__
<div class="grid">__BUDGETS__</div>
<section><h3>__L_LIMITS__</h3><div class="card"><div class="muted" style="font-size:15px;color:var(--ink)">__LIMITS__</div></div></section>
<section><h3>__L_MODELS__</h3><div class="card">__MODELS__</div></section>
<section><h3>__L_RECENT__</h3><div class="card">__USAGE__</div></section>
<div class="foot">__FOOT__</div>
</div></body></html>"""

_DASH_TXT = {
    "en": {"key": "Key", "plan": "Plan", "limits": "Rate limits", "models": "Models", "recent": "Recent requests",
           "online": "Online", "offline": "Offline", "valid": "verified", "invalid": "not verified",
           "vibe": "Vibe Code pool", "api": "Standard API pool", "vibe_h": "vibe models", "api_h": "standard models",
           "nodata": "No budget data", "spent": "spent", "rpm": "requests/min", "tpm": "tokens/min",
           "none": "No requests yet", "alloff": "All models disabled",
           "foot": "Manage prompts, context windows and WorkBuddy sync in the desktop app.",
           "glm_blocked": "GLM-5.4 works in the API pool. Mistral has not opened it to the Vibe Code pool yet (scope 403).",
           "glm_ok": "GLM-5.4 answered through the Vibe Code pool - it is available for your key.",
           "th": ["time", "model", "wallet", "effort", "in", "out", "ms"]},
    "uk": {"key": "Ключ", "plan": "План", "limits": "Ліміти запитів", "models": "Моделі", "recent": "Останні запити",
           "online": "Онлайн", "offline": "Офлайн", "valid": "перевірено", "invalid": "не перевірено",
           "vibe": "Пул Vibe Code", "api": "Пул Standard API", "vibe_h": "vibe-моделі", "api_h": "стандартні моделі",
           "nodata": "Немає даних бюджету", "spent": "витрачено", "rpm": "запитів/хв", "tpm": "токенів/хв",
           "none": "Запитів ще немає", "alloff": "Усі моделі вимкнено",
           "foot": "Промпти, контекст і синхронізація WorkBuddy - у настільній програмі.",
           "glm_blocked": "GLM-5.4 працює в API-пулі. Mistral ще не відкрив його для пулу Vibe Code (scope 403).",
           "glm_ok": "GLM-5.4 відповів через пул Vibe Code - для вашого ключа доступ є.",
           "th": ["час", "модель", "гаманець", "effort", "вхід", "вихід", "мс"]},
}


def _dash_logo():
    """5x5 pixel 'M' in the Mistral colour ramp (yellow -> orange -> red)."""
    grid = ["X...X", "XX.XX", "X.X.X", "X...X", "X...X"]
    cols = ["#FFD800", "#FFAF00", "#FF8205", "#FA500F", "#E10500"]
    out = []
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            out.append('<i style="background:%s"></i>' % (cols[c] if ch == "X" else "transparent"))
    return "".join(out)


def _budget_block(title, kind, hint, node, tx):
    dot = "var(--vibe)" if kind == "v" else "var(--api)"
    head = '<h3><span class="k" style="background:%s"></span>%s</h3><div class="muted">%s</div>' % (
        dot, html.escape(title), html.escape(hint))
    if not node:
        return '<div class="card">%s<div class="big">&mdash;</div><div class="muted">%s</div></div>' % (
            head, html.escape(tx["nodata"]))
    sym = "$" if node["currency"] == "USD" else ""
    pct = max(0.0, min(100.0, float(node["used_pct"])))
    on = int(round(pct / 4.0))
    if pct > 0 and on == 0:
        on = 1
    cells = "".join('<i class="on%s"></i>' % (" hot" if pct > 90 else "") if i < on else "<i></i>" for i in range(25))
    return (
        '<div class="card">%s<div class="big">%s%.2f <small>/ %s%.2f</small></div>'
        '<div class="blocks %s">%s</div>'
        '<div class="row"><span>%s %s%.2f</span><span>%.2f%%</span></div></div>'
    ) % (head, sym, node["left"], sym, node["initial"], kind, cells, html.escape(tx["spent"]), sym,
         node["spent"], node["used_pct"])


def render_dashboard():
    st = state_get()
    lang = "uk" if str(RESOLVED.get("lang") or "en") == "uk" else "en"
    tx = _DASH_TXT[lang]
    b = st.get("budgets") or {}
    lim = st.get("limits") or {}
    disabled = set(CFG.get("disabled_models") or [])
    models = "".join(
        '<span class="chip%s" title="%s">%s</span>' % (
            " v" if d.get("vibe") else "", html.escape(d["id"]), html.escape(d["label"]))
        for d in MODEL_DEFS if available_model(d["id"])
    )
    rows = list(st.get("usage"))[:15]
    if rows:
        body = "".join(
            '<tr><td>%s</td><td>%s</td><td class="%s">%s</td><td>%s</td><td>%d</td><td>%d</td><td>%d</td></tr>' % (
                html.escape(str(r.get("t", ""))), html.escape(str(r.get("model", ""))),
                "vb" if r.get("wallet") == "vibe" else "ab", html.escape(str(r.get("wallet", "api"))),
                html.escape(str(r.get("effort") or "\u2014")), int(r.get("prompt") or 0),
                int(r.get("completion") or 0), int(r.get("ms") or 0))
            for r in rows)
        usage = "<table><tr>%s</tr>%s</table>" % ("".join("<th>%s</th>" % x for x in tx["th"]), body)
    else:
        usage = '<div class="muted">%s</div>' % tx["none"]
    glm = st.get("glm54_vibe")
    note = ""
    if glm == "blocked":
        note = '<div class="note">%s</div>' % html.escape(tx["glm_blocked"])
    elif glm == "ok":
        note = '<div class="note">%s</div>' % html.escape(tx["glm_ok"])
    online = bool(st.get("server_ok"))
    return (
        DASHBOARD_HTML
        .replace("__VARS__", _DASH_DARK if RESOLVED.get("theme") == "dark" else _DASH_LIGHT)
        .replace("__LANG__", lang)
        .replace("__LOGO__", _dash_logo())
        .replace("__PORT__", str(st.get("port", CFG.get("port"))))
        .replace("__ONOFF__", "" if online else "off")
        .replace("__ONLINE__", tx["online"] if online else tx["offline"])
        .replace("__L_KEY__", tx["key"]).replace("__L_PLAN__", tx["plan"])
        .replace("__KEYSTATE__", tx["valid"] if st.get("key_ok") else tx["invalid"])
        .replace("__PLAN__", html.escape(st.get("plan") or "\u2014"))
        .replace("__VER__", APP_VERSION)
        .replace("__NOTE__", note)
        .replace("__BUDGETS__",
                 _budget_block(tx["vibe"], "v", tx["vibe_h"], b.get("vibe"), tx)
                 + _budget_block(tx["api"], "a", tx["api_h"], b.get("api"), tx))
        .replace("__L_LIMITS__", tx["limits"]).replace("__L_MODELS__", tx["models"])
        .replace("__L_RECENT__", tx["recent"])
        .replace("__LIMITS__", ("%s %s &middot; %s %s" % (
            html.escape(str(lim.get("req", "\u2014"))), tx["rpm"],
            html.escape(str(lim.get("tokens", "\u2014"))), tx["tpm"])) if lim else "\u2014")
        .replace("__MODELS__", models or '<span class="muted">%s</span>' % tx["alloff"])
        .replace("__USAGE__", usage)
        .replace("__FOOT__", tx["foot"])
    )


# Only a user-started, direct local gateway. No remote action or activation.
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MistralEmber/" + APP_VERSION

    def log_message(self, fmt, *args):
        pass

    def send_json(self, code, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except Exception:
            pass


    def _host_allowed(self):
        return (self.client_address[0]=="127.0.0.1"
                and self.headers.get("Host","").lower() in ("127.0.0.1:%d"%self.server.server_port,"localhost:%d"%self.server.server_port)
                and not self.headers.get("Origin") and not self.headers.get("Forwarded")
                and not self.headers.get("X-Forwarded-For"))

    def _authorized(self):
        auth=self.headers.get("Authorization","").encode("utf-8")
        return bool(_LOCAL_TOKEN) and hmac.compare_digest(auth,("Bearer "+_LOCAL_TOKEN).encode("utf-8"))

    def do_GET(self):
        if not self._host_allowed():
            self.send_json(403,{"error":{"message":"Local HTTP only"}})
            return
        p=self.path.split("?")[0].rstrip("/") or "/"
        if p=="/":
            raw=render_dashboard().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(raw)
        elif p=="/healthz":
            self.send_json(200,{"ok":True,"app":"MistralEmber · Rebuilt"})
        elif not self._authorized():
            self.send_json(401,{"error":{"message":"Use Rebuilt local session token"}})
        elif p in ("/v1/models", "/models") or p.startswith("/v1/models/") or p.startswith("/models/"):
            models=[{"id":d["id"],"object":"model","owned_by":"mistralai","created":0}
                    for d in MODEL_DEFS if available_model(d["id"])]
            if p in ("/v1/models", "/models"):
                self.send_json(200,{"object":"list","data":models})
            else:
                want = p[len("/v1/models/"):] if p.startswith("/v1/models/") else p[len("/models/"):]
                match=next((d for d in models if d["id"]==want),None)
                self.send_json(200 if match else 404,match or {"error":{"message":"Unknown model"}})
        else:
            self.send_json(404,{"error":{"message":"Unknown route"}})

    def do_POST(self):
        self.close_connection=True
        if not self._host_allowed() or not self._authorized():
            self.send_json(403,{"error":{"message":"Use Rebuilt local session token"}})
            return
        if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
            self.send_json(404,{"error":{"message":"Unknown route"}})
            return
        try:
            length=int(self.headers.get("Content-Length") or 0)
            if not 0<length<=8*1024*1024 or self.headers.get_content_type()!="application/json":
                raise ValueError
            body=json.loads(self.rfile.read(length).decode("utf-8"))
            import wb_models_sync
            requested_model = body["model"]
            mid = wb_models_sync.resolve_model(requested_model)
            if not available_model(mid):
                if mid in MODEL_BY_ID and mid.endswith(VIBE_SUFFIX):
                    self.send_json(400, {"error":{"message":t("embed.vibe"), "code":"vibe_model_unavailable"}})
                    return
                raise ValueError
            if not isinstance(body.get("messages"),list):
                raise ValueError
            wb_models_sync.observe_request(requested_model, mid)
            body["model"] = mid
        except (AttributeError, TypeError, KeyError, ValueError, RecursionError):
            self.send_json(400,{"error":{"message":"Invalid request or unavailable model"}})
            return
        self.proxy_chat(body)

    def proxy_chat(self, body):
        if not str(CFG.get("api_key") or "").strip():
            self.send_json(401, {"error": {"message": "No API key configured in Mistral Gateway."}})
            return
        model = body.get("model", "?")
        stream = bool(body.get("stream"))
        agent_id = (
            model[len("custom-local:"):]
            if isinstance(model, str) and model.startswith("custom-local:")
            else model
        )
        try:
            body = clean_request(body)
            apply_agent_prompt(body, agent_id)
        except (ValueError, TypeError, AttributeError, OSError):
            self.send_json(400, {"error":{"message":"Invalid model or messages"}})
            return
        started = time.time()
        is_vibe = split_model(agent_id)[1]
        log("REQ %s | wallet=%s | effort=%s | stream=%s | msgs=%d | tools=%d" % (
            body.get("model"),
            "vibe" if is_vibe else "api",
            body.get("reasoning_effort") or "-",
            stream,
            len(body.get("messages") or []),
            len(body.get("tools") or []),
        ))

        def send_upstream(payload):
            req = urllib.request.Request(
                UPSTREAM + "/v1/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers=upstream_headers(),
            )
            return _upstream(req, timeout=120)

        resp = None
        for attempt in range(4):
            try:
                resp = send_upstream(body)
                break
            except urllib.error.HTTPError as e:
                raw = e.read()
                if e.code == 422 and attempt < 3 and repair_from_422(body, raw):
                    log("REPAIR 422 -> retry %d (%s)" % (attempt + 1, agent_id))
                    continue
                if e.code == 400 and b"reasoning_effort" in raw and body.get("reasoning_effort"):
                    log("RETRY without reasoning_effort: %s" % agent_id)
                    body.pop("reasoning_effort", None)
                    continue
                if e.code == 401:
                    set_verified_details(None,False,t("embed.no_api",code=401))
                    self.send_json(401,{"error":{"message":t("embed.no_api",code=401)}})
                    return
                if e.code in (403,404):
                    extra = {}
                    if is_vibe:
                        blocked = [x for x in (STATE.get("vibe_blocked") or ()) if x != agent_id]
                        blocked.append(agent_id)
                        extra["vibe_blocked"] = blocked
                    state_set(models=[x for x in STATE.get("models",()) if x != agent_id],
                              **({"glm54_vibe":"blocked"} if agent_id=="zai-glm-5-4-vibe" else {}), **extra)
                    msg = t("embed.denied")
                    state_set(last_error=msg)
                    self.send_json(e.code, {"error": {"message": msg}})
                    return
                log("UPSTREAM %s %s" % (agent_id, e.code))
                state_set(last_error=t("embed.no_api",code=e.code))
                self.send_json(e.code, _err_body(raw))
                return
            except Exception as e:
                log("UPSTREAM FAIL %s: %r" % (agent_id, e))
                state_set(last_error=t("embed.service"))
                self.send_json(502, {"error": {"message": t("embed.service")}})
                return

        if resp is None:
            self.send_json(502, {"error": {"message": "upstream unavailable"}})
            return

        state_set(last_error="")
        # Capture rate-limit headers returned by chat completions at zero extra cost
        try:
            h = resp.headers
            if h.get("x-ratelimit-limit-req-minute"):
                state_set(limits={
                    "req": h.get("x-ratelimit-limit-req-minute"),
                    "tokens": h.get("x-ratelimit-limit-tokens-minute"),
                })
        except Exception:
            pass

        if stream:
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            def write_chunk(payload):
                self.wfile.write(b"%x\r\n" % len(payload) + payload + b"\r\n")
                self.wfile.flush()

            # Read upstream lines on a worker thread so keepalives never trip BufferedReader socket timeout
            line_q = queue.Queue(maxsize=256)
            stop_ev = threading.Event()

            def pump_lines():
                try:
                    while not stop_ev.is_set():
                        chunk = resp.readline()
                        if not chunk:
                            line_q.put(None)
                            break
                        line_q.put(chunk)
                except Exception as exc:
                    line_q.put(("__ERR__", exc))

            threading.Thread(target=pump_lines, daemon=True).start()

            final_usage = None
            lines = 0
            keepalives = 0
            try:
                while True:
                    try:
                        item = line_q.get(timeout=10.0)
                    except queue.Empty:
                        write_chunk(b": keepalive\n\n")
                        keepalives += 1
                        continue

                    if item is None:
                        break
                    if isinstance(item, tuple) and len(item) == 2 and item[0] == "__ERR__":
                        raise item[1]

                    line = item.decode("utf-8", "replace").rstrip("\r\n")
                    if line.startswith("data: ") and '"usage"' in line:
                        try:
                            obj = json.loads(line[6:])
                        except Exception:
                            obj = None
                        if isinstance(obj, dict):
                            if obj.get("usage"):
                                final_usage = obj["usage"]
                            if not obj.get("choices"):
                                continue
                    write_chunk((clean_stream_line(line) + "\n").encode("utf-8"))
                    lines += 1

                record_usage(
                    agent_id,
                    final_usage,
                    int((time.time() - started) * 1000),
                    body.get("reasoning_effort"),
                )
                log("STREAM OK %s | wallet=%s | lines=%d | keepalive=%d" % (
                    agent_id, "vibe" if is_vibe else "api", lines, keepalives))
            except (BrokenPipeError, ConnectionResetError) as e:
                log("STREAM CLIENT GONE %s | %r" % (agent_id, e))
            except Exception as e:
                log("STREAM ERROR %s | %r" % (agent_id, e))
            finally:
                stop_ev.set()
                try:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except Exception:
                    pass
                try:
                    resp.close()
                except Exception:
                    pass
            return

        raw = resp.read()
        resp.close()
        try:
            obj = clean_response(json.loads(raw.decode("utf-8")))
        except Exception:
            self.send_json(502, {"error": {"message": "bad upstream body"}})
            return
        record_usage(
            agent_id,
            obj.get("usage"),
            int((time.time() - started) * 1000),
            body.get("reasoning_effort"),
        )
        out = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        try:
            self.wfile.write(out)
        except Exception:
            pass


def _err_body(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {"error": {"message": raw.decode("utf-8", "replace")[:600]}}


# --------------------------------------------------------------------- server thread

SERVER = {"obj": None, "thread": None, "port": None, "error": ""}


def _persistent_token():
    """Токен локального шлюзу, який переживає перезапуск (щоб models.json CLI лишався дійсним)."""
    try:
        path = DATA_DIR / "local_token"
    except TypeError:
        return secrets.token_urlsafe(32)
    try:
        tok = path.read_text(encoding="utf-8").strip()
        if 30 <= len(tok) <= 200:
            return tok
    except OSError:
        pass
    tok = secrets.token_urlsafe(32)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tok, encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError:
        pass
    return tok


def local_token():
    return _LOCAL_TOKEN or ""

def start_server_auto():
    """Original Ember fallback, using bind as the single authority. No probing
    or terminating other applications. Keep the configured port unchanged."""
    base = int(CFG.get("port", DEFAULT_PORT))
    for candidate in range(base, min(65536,base+PORT_SCAN)):
        if start_server(candidate):
            state_set(port_note=t("parity.port_shift", requested=base, actual=candidate)
                      if candidate != base else "")
            return True
        if not CFG.get("api_key") or not STATE.get("key_ok"):
            return False
    SERVER["error"] = t("parity.ports_busy", first=base, last=min(65535,base+PORT_SCAN-1))
    state_set(last_error=SERVER["error"])
    return False


def start_server(port=None):
    global _LOCAL_TOKEN
    if not CFG.get("api_key") or not STATE.get("key_ok"):
        return False
    port=int(port or CFG.get("port",DEFAULT_PORT))
    if not 1024 <= port <= 65535:
        SERVER["error"]=t("toast.port_bad")
        return False
    if SERVER["obj"] is not None and SERVER["port"]==port:
        return True
    try:
        ensure_data_dir()
        class LocalServer(ThreadingHTTPServer):
            allow_reuse_address=False
            daemon_threads=True
            def server_bind(self):
                if os.name == "nt":
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                super().server_bind()
            def get_request(self):
                sock,addr=super().get_request()
                sock.settimeout(15)
                return sock,addr
        srv = LocalServer(("127.0.0.1",port), Handler)
    except OSError:
        SERVER["error"]=t("embed.busy",port=port)
        return False
    if SERVER["obj"] is not None:
        stop_server()
    _LOCAL_TOKEN=_persistent_token()
    thread=threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":0.1},daemon=True,name="MistralEmber · loopback")
    SERVER.update(obj=srv,thread=thread,port=port,error="")
    state_set(server_ok=True,port=port,port_note="",last_error="",wb_ok=None,wb_status="")
    thread.start()
    sync_approved()
    return True

def stop_server():
    global _LOCAL_TOKEN
    _LOCAL_TOKEN=None
    srv=SERVER.get("obj")
    if srv is not None:
        srv.shutdown()
        srv.server_close()
    SERVER.update(obj=None,thread=None,port=None)
    state_set(server_ok=False,port_note="",port=CFG.get("port",DEFAULT_PORT),wb_ok=None,wb_status="")

def shutdown():
    clear_active_key()
    stop_server()

def default_workbuddy_models_path():
    base = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".workbuddy-ai"
    return base / "models.json"


def workbuddy_models_path():
    custom = str(CFG.get("workbuddy_path") or "").strip()
    if custom:
        p = Path(custom).expanduser()
        if not p.is_absolute() or p.drive.startswith(("//", "\\\\")) or ".." in p.parts:
            raise ValueError(t("embed.wb_path"))
        if p.is_dir():
            return p / "models.json"
        return p
    return default_workbuddy_models_path()


def build_wb_entry(defn, port, context):
    return {
        "id": defn["id"],
        "name": defn["label"],
        "vendor": "Custom",
        "url": "http://127.0.0.1:%d/v1" % port,
        "apiKey": local_token(), "managedBy": "AI-Sync-Hub-Rebuilt/MistralEmber",
        "supportsToolCall": True,
        "supportsImages": bool(defn["vision"]),
        "supportsReasoning": True,
        "useCustomProtocol": False,
        "maxInputTokens": int(context),
        "maxOutputTokens": 65536,
        "contextWindow": int(context),
        "thinkingLevelMap": defn["map"],
        "reasoning": {
            "defaultEffort": defn["default_effort"],
            "supportedEfforts": defn["efforts"],
            "canDisableThinking": bool(defn.get("can_disable")),
            "thinkingLevelMap": defn["map"],
        },
    }



WB_OWNER = "AI-Sync-Hub-Rebuilt/MistralEmber"


def _original_entry(item):
    """Adopt only a byte-for-byte semantic match for the original generator.
    A matching ID or 'local' alone does NOT grant ownership of a user's entry."""
    if not isinstance(item,dict) or item.get("apiKey") != "local":
        return False
    mid=item.get("id")
    if not isinstance(mid,str) or mid not in MODEL_BY_ID:
        return False
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9]\d{3,4})/v1", str(item.get("url","")))
    window = item.get("contextWindow")
    if not match or not 1024<=int(match[1])<=65535 or window not in CONTEXT_CHOICES:
        return False
    source = build_wb_entry(MODEL_BY_ID[mid],int(match[1]),window)
    source.pop("managedBy")
    source["apiKey"]="local"
    return item == source


def _read_workbuddy():
    path=_checked(workbuddy_models_path())
    if (path.name.lower()!="models.json" or not path.is_absolute()
            or path.drive.startswith(("//", "\\\\")) or ".." in path.parts):
        raise ValueError(t("embed.wb_path"))
    raw=None
    if path.exists():
        gateway._verify_entry(path.lstat(),False)
        if path.stat().st_size>4*1024*1024:
            raise ValueError(t("embed.wb_format"))
        raw=path.read_bytes()
    obj=json.loads((raw if raw is not None else b"[]").decode("utf-8-sig"),object_pairs_hook=gateway._distinct_fields)
    items=obj.get("models") if isinstance(obj,dict) else obj
    if not isinstance(items,list):
        raise ValueError(t("embed.wb_format"))
    return path,raw,obj,items


def legacy_count():
    try:
        return sum(_original_entry(v) for v in _read_workbuddy()[3])
    except (OSError,TypeError,ValueError,RecursionError):
        return 0


def auto_sync_enabled():
    try:
        return (CFG.get("sync_workbuddy") is True and bool(CFG.get("sync_target"))
                and str(workbuddy_models_path())==CFG["sync_target"])
    except (ValueError, OSError):
        return False


def sync_approved():
    if not auto_sync_enabled() or not (SERVER.get("obj") and local_token()):
        return None
    ok,msg=update_workbuddy()
    state_set(wb_ok=ok,wb_status=msg)
    return ok


def update_workbuddy(*,remove=False,create=False,adopt=False):
    """Explicit local sync. Preserve other clients, reject ambiguous IDs and
    never store a provider key. Adoption of original rows requires a user click."""
    if not remove and not (SERVER.get("obj") and local_token()):
        return False,t("embed.start_first")
    try:
        path,raw,obj,items=_read_workbuddy()
        if raw is None and not create:
            return False,t("embed.no_wb")
        original=[d for d in items if not remove and adopt and _original_entry(d)]
        keep=[d for d in items if not (isinstance(d,dict) and d.get("managedBy")==WB_OWNER
              and isinstance(d.get("id"),str) and d["id"] in MODEL_BY_ID)
              and not (adopt and not remove and _original_entry(d))]
        new=[] if remove else [
            build_wb_entry(d,SERVER["port"],CFG["contexts"].get(d["id"],d["context"]))
            for d in MODEL_DEFS if available_model(d["id"])
        ]
        if any(isinstance(d,dict) and "id" in d and not isinstance(d["id"],str) for d in keep):
            return False,t("embed.wb_format")
        if {d["id"] for d in new} & {d.get("id") for d in keep if isinstance(d,dict)}:
            return False,t("embed.wb_conflict")
        if keep==items and remove:
            return True,t("embed.removed")
        payload=dict(obj,models=keep+new) if isinstance(obj,dict) else keep+new
        if create:
            path.parent.mkdir(parents=True,exist_ok=True)
        if original:
            # Only known legacy rows, with the original fixed "local" marker;
            # no unrelated models, client credentials or whole-profile backup.
            ensure_data_dir()
            backup = _checked(DATA_DIR / "legacy-workbuddy-models.json")
            if backup.exists() and json.loads(backup.read_text("utf-8")) != original:
                return False,t("embed.wb_conflict")
            if not backup.exists():
                with backup.open("x",encoding="utf-8") as fh:
                    json.dump(original,fh,ensure_ascii=False,indent=2)
                    fh.flush()
                    os.fsync(fh.fileno())
        if (path.exists() != (raw is not None)) or (raw is not None and _checked(path).read_bytes()!=raw):
            return False,t("embed.changed")
        body=json.dumps(payload,ensure_ascii=False,indent=2)+"\n"
        if raw is None:
            with _checked(path).open("x",encoding="utf-8") as fh:
                fh.write(body)
        elif keep+new != items:
            _atomic(path,body)
        msg=t("embed.removed") if remove else t("embed.synced",n=len(new))
        state_set(wb_ok=True,wb_status=msg)
        return True,msg
    except (ValueError,TypeError,OSError,RecursionError):
        return False,t("embed.wb_format")
