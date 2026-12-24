"""Manual model similarity: official runtime assets, no browser or answer uploads."""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
from threading import Lock
from time import monotonic
import json
import math
import re
from collections import OrderedDict
from secrets import token_urlsafe


SOURCE = "https://lm.ikale.io/data/"
SDK_VERSION = "0.3.0"
MANIFEST_LIMIT = 512 * 1024
CHUNKS_LIMIT = 48 * 1024 * 1024
RAW_LIMIT = 96 * 1024 * 1024
MAX_ANSWER = 12000
PART = re.compile(r"shared_detector\.bin\.[a-f0-9]{16,64}\.(0|[1-9][0-9]{0,2})\.zst\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
_DETECTOR = "shared_detector.bin"
_LOCK = Lock()
_ROUNDS: OrderedDict = OrderedDict()
_MEM = (None, None)

class OnlineUnavailable(Exception):
    """No new result should be shown, even if a detector is in memory."""

class SourceIncompatible(Exception):
    """Provider data changed, is incomplete or fails integrity checks."""

class ScorerMissing(Exception):
    """The pinned official SDK or a packaged binary dependency is unavailable."""

def _sdk():
    """Production worker runs in its own verified environment, never the Hub's."""
    try:
        import sys
        from importlib.metadata import version
        if sys.version_info[:2] != (3, 14):
            raise ImportError("requires the pinned CPython 3.14 worker runtime")
        expected = {"lmfpd": SDK_VERSION, "numpy": "2.5.5", "wasmtime": "51.0.0",
                    "zstandard": "0.26.0", "requests": "2.33.0"}
        for name, want in expected.items():
            if version(name) != want:
                raise ImportError("unsupported worker dependency")
        import lmfpd
        return lmfpd
    except Exception:
        raise ScorerMissing() from None


def _manifest():
    try:
        b = json.loads(_public_get("bundle.json", MANIFEST_LIMIT, 12))
        if b["schema"] != "lmfpd-data-v1" or b["detector_schema"] != "shared-detector-v2":
            raise SourceIncompatible()
        stamp = b["built_at"]
        if not isinstance(stamp,str) or not 15 <= len(stamp) <= 45:
            raise SourceIncompatible()
        datetime.fromisoformat(stamp)
        ref = b["files"][_DETECTOR]
        parts, amount, digest = ref["parts"], ref["bytes"], ref["sha256"]
        if (not isinstance(parts,list) or not 1 <= len(parts) <= 24 or
            any(not isinstance(p,str) or not PART.fullmatch(p) for p in parts) or
            [int(PART.fullmatch(p).group(1)) for p in parts] != list(range(len(parts))) or
            type(amount) is not int or not 0 < amount <= CHUNKS_LIMIT or
            not isinstance(digest,str) or not SHA.fullmatch(digest) or
            not isinstance(b["models"],list) or not 1 <= len(b["models"]) <= 512):
            raise SourceIncompatible()
        return b, parts, amount, digest
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        raise SourceIncompatible() from None

def _decode(engine, b, parts, amount, digest):
    # Only the loader is adapted. Once official bytes are vetted, the pinned
    # SDK's decoder and compatibility check create its own public Detector.
    # Public load() cannot disable its persistent stale-while-revalidate cache.
    # No adapter replaces the SDK parser, challenge generator or scorer.
    try:
        import zstandard
        from lmfpd._codec import decode_detector
        from lmfpd._data import _reference_data
    except (ImportError,OSError):
        raise ScorerMissing() from None
    data = bytearray()
    stop=monotonic()+47
    for p in parts:
        remain = stop-monotonic()
        if remain <= 0:
            raise OnlineUnavailable()
        data.extend(_public_get("chunks/"+p, amount-len(data), remain))
    if len(data) != amount:
        raise SourceIncompatible()
    try:
        with zstandard.ZstdDecompressor().stream_reader(data, read_across_frames=True) as reader:
            raw=reader.read(RAW_LIMIT+1)
        if not raw or len(raw)>RAW_LIMIT:
            raise SourceIncompatible()
        if not (compare_digest(sha256(raw).hexdigest(),digest) or
                compare_digest(sha256(data).hexdigest(),digest)):
            raise SourceIncompatible()
        return engine.Detector(*_reference_data(b,decode_detector(raw)))
    except Exception:
        raise SourceIncompatible() from None

def create_round(count):
    if type(count) is not int or count not in (1,3):
        raise ValueError("sample_count")
    engine=_sdk()
    live,_,_,_=_manifest()  # fresh origin before creating every round
    samples=engine.generate_challenges(count)
    token=token_urlsafe(24)
    with _LOCK:
        _ROUNDS[token]=(monotonic()+7200,tuple(s["expected_count"] for s in samples))
        while len(_ROUNDS)>32:
            _ROUNDS.popitem(last=False)
    return {"round":token,"challenges":samples,"reference":live["built_at"]}

def verify(token, answers):
    global _MEM
    if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}",token):
        raise ValueError("round")
    with _LOCK:
        record=_ROUNDS.get(token)
    if record is None or record[0] < monotonic():
        raise ValueError("round")
    counts=record[1]
    if (not isinstance(answers,list) or len(answers)!=len(counts)
        or any(not isinstance(s,str) or len(s)>MAX_ANSWER or not s.strip() for s in answers)):
        raise ValueError("answers")
    engine=_sdk()
    # If this request cannot reach the origin, even an in-memory scorer can't
    # return a result. Changed manifest or model-name data forces reload.
    b, parts, amount, digest=_manifest()
    key=(digest, sha256(json.dumps(b,sort_keys=True).encode()).hexdigest())
    with _LOCK:
        if _MEM[0]!=key:
            _MEM=(key,_decode(engine,b,parts,amount,digest))
        detector=_MEM[1]
        try:
            a=detector.analyze([{"text":reply,"expected_count":count} for reply,count in zip(answers,counts)])
        except Exception:
            raise SourceIncompatible() from None
    def pvalue(v):
        return float(v) if isinstance(v,(int,float)) and math.isfinite(v) and 0<=v<=1 else None
    use = a.get("used_outputs",0)
    probability = use==3 and a.get("probability_status")=="reference_calibrated"
    ranked = [{"id":str(x.get("model",""))[:100],
               "label":str(x.get("display_name") or x.get("model") or "")[:120],
               "probability":pvalue(x.get("probability")) if probability else None}
              for x in (a.get("results") or [])[:512]]
    validation = [{"count":int(x.get("parsed_numbers",0)),
                   "minimum":int(x.get("minimum_numbers",0)),
                   "accepted":bool(x.get("accepted"))} for x in (a.get("diagnostics") or [])]
    return {"reference":b["built_at"],"decision":a.get("decision"),"used":use,
            "models":ranked,"validation":validation}


# Private, single-worker protocol. No HTTP listener, shell, external model or account.
# The launcher must verify bundle/wheel hashes, isolate this interpreter and sandbox
# worker filesystem and egress. Never run arbitrary local draft modules automatically.
MAX_FRAME = 192 * 1024
ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")

def _unique(items):
    d = {}
    for k, v in items:
        if k in d:
            raise ValueError("duplicate")
        d[k] = v
    return d

def dispatch(frame):
    ident = None
    try:
        if not isinstance(frame, dict) or not isinstance(frame.get("id"), str) or not ID.fullmatch(frame["id"]):
            raise ValueError("input")
        ident = frame["id"]
        if set(frame) != {"id", "op", "payload"} or not isinstance(frame["payload"], dict):
            raise ValueError("input")
        op, payload = frame["op"], frame["payload"]
        if op == "health" and not payload:
            result = {"protocol": "model-similarity@1", "sdk": SDK_VERSION}
        elif op == "round" and set(payload) == {"count"}:
            result = create_round(payload["count"])
            samples = result["challenges"]
            if not isinstance(samples, (list, tuple)) or len(samples) != payload["count"]:
                raise SourceIncompatible()
            clean = []
            for item in samples:
                prompt, count = item["prompt"], item["expected_count"]
                if not isinstance(prompt,str) or not 0 < len(prompt) <= 12000 or type(count) is not int or not 0 < count <= 12000:
                    raise SourceIncompatible()
                clean.append({"prompt": prompt, "expected_count": count})
            result = {"round": result["round"], "challenges": clean, "reference": result["reference"]}
        elif op == "verify" and set(payload) == {"round", "answers"}:
            result = verify(payload["round"], payload["answers"])
        else:
            raise ValueError("input")
        return {"id": ident, "ok": True, "result": result}
    except OnlineUnavailable:
        error = "offline"
    except SourceIncompatible:
        error = "reference"
    except ScorerMissing:
        error = "sdk"
    except ValueError as exc:
        error = "expired" if str(exc) == "round" else "input"
    except Exception:
        error = "internal"
    return {"id": ident, "ok": False, "error": error}

def serve(source, sink):
    while True:
        line = source.readline(MAX_FRAME + 1)
        if not line:
            return
        if len(line) > MAX_FRAME or not line.endswith(b"\n"):
            # Close this pipe after a malformed/overlarge frame; never parse a
            # partial second frame as a new request.
            return
        try:
            frame = json.loads(line.decode("utf-8"), object_pairs_hook=_unique,
                               parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
            reply = dispatch(frame)
            raw = json.dumps(reply, ensure_ascii=True, allow_nan=False,
                             separators=(",", ":")).encode("ascii")
            if len(raw) > MAX_FRAME:
                raise ValueError("response too large")
        except (ValueError, RecursionError, TypeError, OverflowError):
            raw = b'{"id":null,"ok":false,"error":"input"}'
        sink.write(raw + b"\n")
        sink.flush()

# The network is owned by Core's fixed-URL reference broker. No reply is ever included
# in a broker request: the only permitted signals are "manifest" and "next".
import sys
def _private_get(path,maximum,budget):
    if path=="bundle.json":kind="manifest"
    elif path.startswith("chunks/") and PART.fullmatch(path[7:]):kind="next"
    else:raise SourceIncompatible()
    sys.stdout.buffer.write(json.dumps({"reference":kind},separators=(",",":")).encode()+b"\n")
    sys.stdout.buffer.flush()
    line=sys.stdin.buffer.readline(1025)
    if not line.endswith(b"\n") or len(line)>1024:raise SourceIncompatible()
    try:hdr=json.loads(line)
    except Exception:raise SourceIncompatible() from None
    if hdr=={"error":"offline"}:raise OnlineUnavailable()
    if type(hdr) is not dict or set(hdr)!={"size","path"} or hdr["path"]!=path or type(hdr["size"]) is not int or not 0<=hdr["size"]<=maximum:
        raise SourceIncompatible()
    blob=sys.stdin.buffer.read(hdr["size"])
    if len(blob)!=hdr["size"]:raise SourceIncompatible()
    return blob
_public_get=_private_get
def _harden():
    # Defense in depth for reviewed, pinned code only; no untrusted Python is supported.
    # This is an application boundary, not a claim to be an OS sandbox.
    import os
    from pathlib import Path
    base=Path(sys.executable).resolve().parent
    code=Path(__file__).resolve()
    def audit(event,args):
        if event.startswith(("socket.","subprocess.","winreg.","os.system","os.startfile","os.spawn")):
            raise PermissionError("not available in comparison worker")
        if event in {"os.remove","os.rename","os.rmdir","os.mkdir","os.link","os.symlink","os.chmod","os.truncate","os.utime"}:
            raise PermissionError("comparison worker has no write capability")
        if event=="open":
            filename,mode,flags=args
            if isinstance(filename,int):return
            if (isinstance(mode,str) and any(m in mode for m in "wax+")) or (isinstance(flags,int) and flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)):
                raise PermissionError("comparison worker has no write capability")
            path=Path(os.fsdecode(filename)).resolve()
            if path!=code and not path.is_relative_to(base):
                raise PermissionError("outside comparison runtime")
    sys.addaudithook(audit)
if __name__=="__main__":
    _harden()
    serve(sys.stdin.buffer,sys.stdout.buffer)

