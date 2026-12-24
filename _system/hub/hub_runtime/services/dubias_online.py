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

import requests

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
    try:
        import sys
        from pathlib import Path
        from importlib.machinery import PathFinder
        from importlib.metadata import distributions
        root = Path(__file__).resolve().parents[3] / "vendor" / "dubias"
        if not root.is_dir() or root.resolve() != root:
            raise ImportError("missing or redirected module directory")
        expected = {"lmfpd": SDK_VERSION, "numpy": "2.5.5", "wasmtime":"51.0.0", "zstandard":"0.26.0"}
        found = {d.metadata["Name"].lower():d.version for d in distributions(path=[str(root)])}
        for name,want in expected.items():
            spec=PathFinder.find_spec(name,[str(root)])
            if found.get(name)!=want or spec is None or not spec.origin or not Path(spec.origin).resolve().is_relative_to(root):
                raise ImportError("unsupported packaged module")
            loaded = sys.modules.get(name)
            where = getattr(loaded,"__file__",None)
            if loaded is not None and (not where or not Path(where).resolve().is_relative_to(root)):
                raise ImportError("untrusted module already loaded")
        if str(root) not in sys.path:
            sys.path.insert(0,str(root))
        import lmfpd
        return lmfpd
    except Exception:
        raise ScorerMissing() from None

def _public_get(path: str, maximum: int, budget: float) -> bytes:
    # A fixed HTTPS origin, no redirects, cookies, credentials, Referrer, external
    # proxies or query parameters. The caller never passes any answer text here.
    if path != "bundle.json" and (not path.startswith("chunks/") or not PART.fullmatch(path[7:])):
        raise SourceIncompatible()
    stop = monotonic() + budget
    try:
        with requests.Session() as client:
            client.trust_env = False
            with client.get(SOURCE + path, headers={"Cache-Control": "no-cache, no-store",
                    "Pragma": "no-cache", "Accept-Encoding": "identity"}, stream=True,
                    timeout=(min(5,budget), min(8,budget)), allow_redirects=False) as response:
                if response.status_code != 200:
                    raise OnlineUnavailable()
                size = response.headers.get("Content-Length")
                if size is not None and (not size.isdecimal() or int(size) > maximum):
                    raise SourceIncompatible()
                data = bytearray()
                for part in response.iter_content(65536):
                    data.extend(part)
                    if len(data) > maximum:
                        raise SourceIncompatible()
                    if monotonic() > stop:
                        raise OnlineUnavailable()
                return bytes(data)
    except requests.RequestException:
        raise OnlineUnavailable() from None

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
