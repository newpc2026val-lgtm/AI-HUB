"""Core-owned thermal view assets; the catalog package is declarative only.

No driver, device query, process launch, network request or authorization prompt.
A future signed companion must be explicitly installed & validated by the host
and publish a timestamped snapshot. Until then missing readings stay None.
"""
from pathlib import Path
from core.registry import ROOT, bounded
THERMAL_ID = "hub.temperatures"
ASSETS = {"host.mjs": "text/javascript; charset=utf-8","thermal.css":"text/css; charset=utf-8"}
def asset(path):
    if type(path) is not str or not path.startswith("/thermal/"): return None
    name = path[9:]
    if name not in ASSETS: return None
    try: return bounded(ROOT/"core"/"views"/"thermal"/name, 64*1024), ASSETS[name]
    except (ValueError, OSError): return None
def unavailable():
    """Data-plane contract of the *absent* trusted companion (no side effects)."""
    return {"status":"unavailable","source":None,"observedAt":None,
            "cpu":{"temperatureC":None,"cores":[]},"gpu":{"temperatureC":None}}
