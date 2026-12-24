"""Trusted first-party host boundary; installed modules are declarative, never executable.
Only the optional comparison view is routed here; no generic plugin/file/prompt API.
The scoring backend defaults to unavailable until a verified separate release is installed.
"""
import math
import re
import threading
from pathlib import Path
from core.registry import ROOT, SIM_ID, bounded
from core.similarity_runtime import WorkerTransport, MissingRuntime

_PREFIX = "/similarity/"
_VIEW = ROOT / "core/views/model_similarity"
_LOGOS = frozenset(("aws","bytedance","claude","deepseek","gemini","grok","hunyuan","kimi",
                    "meta","minimax","openai","qwen","stepfun","xiaomimimo","zai"))
_ASSETS = {
    **{name:"text/javascript; charset=utf-8" for name in ("host.mjs","appearance.mjs","card.mjs")},
    "card.css":"text/css; charset=utf-8",
    **{"assets/"+key+".svg":"image/svg+xml" for key in _LOGOS},
}
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32}\Z")
_ERRORS = frozenset(("input","expired","offline","reference","sdk","internal","busy","disabled"))
_SAFE_DECISIONS = frozenset(("scored","partial","unscorable","not_model","model","uncertain","insufficient","diagnostic","ambiguous",
                             "identified","matched","inconclusive","unknown"))

def asset(path):
    """Resolve exact packaged filenames only; never serve installation paths or archives."""
    if not isinstance(path,str) or not path.startswith(_PREFIX):
        return None
    name = path[len(_PREFIX):]
    mime = _ASSETS.get(name)
    if not mime:
        return None
    try:
        return bounded(_VIEW / name, 128 * 1024), mime
    except (ValueError, OSError):
        return None

def _int(v,lo,hi):
    return type(v) is int and lo <= v <= hi

def _text(v,n):
    return type(v) is str and 0 < len(v) <= n and not any(ord(c)<32 and c not in "\t\r\n" for c in v)

def _token(v):
    return type(v) is str and _TOKEN.fullmatch(v) is not None

def _stamp(v):
    if not _text(v,45):return False
    from datetime import datetime
    try:
        datetime.fromisoformat(v)
    except (ValueError,OverflowError):
        return False
    return True

def _validated(event):
    if type(event) is not dict or set(event)!={"op","payload"} or type(event["payload"]) is not dict:
        return None
    op,p = event["op"],event["payload"]
    if op=="round" and set(p)=={"count"} and type(p["count"]) is int and p["count"] in (1,3):
        return op,dict(p)
    if (op=="verify" and set(p)=={"round","answers"} and _token(p["round"])
            and type(p["answers"]) is list and len(p["answers"]) in (1,3)
            and all(_text(a,12000) and a.strip() for a in p["answers"])):
        return op,{"round":p["round"],"answers":list(p["answers"])}
    return None

def _result(op, p, response):
    if type(response) is not dict:return {"error":"reference"}
    if "error" in response:
        code=response.get("error")
        return {"error":code if type(code) is str and code in _ERRORS else "internal"}
    if not _stamp(response.get("reference")):return {"error":"reference"}
    ref=response["reference"]
    if op=="round":
        rows=response.get("challenges")
        if (not _token(response.get("round")) or type(rows) is not list or len(rows)!=p["count"]
            or any(type(x) is not dict or not _text(x.get("prompt"),12000)
                   or not _int(x.get("expected_count"),1,12000) for x in rows)):return {"error":"reference"}
        return {"round":response["round"],"reference":ref,"challenges":[
            {"prompt":x["prompt"],"expected_count":x["expected_count"]} for x in rows]}
    used, models, validation=response.get("used"),response.get("models"),response.get("validation")
    if (not _int(used,0,len(p["answers"])) or type(models) is not list or len(models)>512
        or type(validation) is not list or len(validation)!=len(p["answers"])):return {"error":"reference"}
    safe=[]
    for x in models:
        if type(x) is not dict or not _text(x.get("id"),100) or not _text(x.get("label"),120):
            return {"error":"reference"}
        prob=x.get("probability")
        if prob is not None and (type(prob) not in (float,int) or not math.isfinite(prob) or not 0<=prob<=1):
            return {"error":"reference"}
        safe.append({"id":x["id"],"label":x["label"],"probability":prob if used==3 else None})
    checks=[]
    for row in validation:
        if (type(row) is not dict or type(row.get("accepted")) is not bool or
            not _int(row.get("count"),0,12000) or not _int(row.get("minimum"),0,12000)):return {"error":"reference"}
        checks.append({k:row[k] for k in ("accepted","count","minimum")})
    decision=response.get("decision")
    return {"reference":ref,"used":used,"decision":decision if type(decision) is str and decision in _SAFE_DECISIONS else None,
            "models":safe,"validation":checks}

class SimilarityBridge:
    """One in-flight, memory-only; reset invalidates in-flight replies on disable/close."""
    def __init__(self,store,*,_transport_factory=None):
        self._store=store
        self._factory=WorkerTransport if _transport_factory is None else _transport_factory
        self._transport=None
        self._gate=threading.Lock()
        self._meta=threading.Lock()
        self._generation=0

    def _enabled(self):
        try:
            return any(m["id"]==SIM_ID and m.get("local") is False and m.get("installed") is True
                       and m.get("valid") is True and m.get("enabled") is True
                       and m["view"]["type"]=="model-similarity" for m in self._store.snapshot()["items"])
        except (ValueError,KeyError,OSError,TypeError):
            return False

    def request(self,event):
        parsed=_validated(event)
        if parsed is None:return {"error":"input"}
        if not self._enabled():return {"error":"disabled"}
        if not self._gate.acquire(blocking=False):return {"error":"busy"}
        try:
            op,p=parsed
            with self._meta:
                gen=self._generation
                if not self._enabled():return {"error":"disabled"}
                if self._factory is None:return {"error":"sdk"}
                if self._transport is None:self._transport=self._factory()
                transport=self._transport
            value=transport.request(op,p)
            with self._meta:
                if gen!=self._generation or not self._enabled():return {"error":"disabled"}
            return _result(op,p,value)
        except MissingRuntime:
            return {"error":"sdk"}
        except Exception:
            return {"error":"internal"}
        finally:
            self._gate.release()

    def reset(self):
        with self._meta:
            self._generation+=1
            t=self._transport
            self._transport=None
        if t is not None:
            try:t.close()
            except Exception:pass
