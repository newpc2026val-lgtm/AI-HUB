"""Declarative local workspace extension. No author code or arbitrary host slots."""
from pathlib import Path
import json,re
from core.contract import matches
ROOT=Path(__file__).resolve().parents[1]
SPEC=json.loads((ROOT/"core/workspace.schema.json").read_bytes())
PREFIX="/workspace/"
ASSETS={"host.mjs":"text/javascript; charset=utf-8","workspace.css":"text/css; charset=utf-8"}
def asset(path):
    if type(path) is not str or not path.startswith(PREFIX):return None
    name=path[len(PREFIX):]
    if name not in ASSETS:return None
    from core.registry import bounded
    try:return bounded(ROOT/"core/views/local_workspace"/name,64*1024),ASSETS[name]
    except (ValueError,OSError):return None
def _check(s,v):
    if "$ref" in s:return _check(SPEC["$defs"][s["$ref"].split("/")[-1]],v)
    if "oneOf" in s:return sum(_check(o,v) for o in s["oneOf"])==1
    if s.get("type")=="boolean":return type(v) is bool
    if s.get("type")=="object":return type(v) is dict and set(s["required"])<=set(v)<=set(s["properties"]) and all(_check(s["properties"][k],x) for k,x in v.items())
    if s.get("type")=="array":
        return (type(v) is list and s.get("minItems",0)<=len(v)<=s.get("maxItems",16) and
                all(_check(s["items"],x) for x in v) and (not s.get("uniqueItems") or len(set(v))==len(v)))
    return matches(s,v,SPEC["$defs"])
def validate(m):
    if not _check(SPEC,m):return False
    fields=m["view"]["fields"]
    if len({x["id"] for x in fields})!=len(fields):return False
    slots=set(m["contributes"])
    if not {"sidebar.items@1","navigation.routes@1"}<=slots:return False
    for row in fields:
        if row["type"]=="choice":
            ids={o["id"] for o in row["options"]}
            if len(ids)!=len(row["options"]) or row["default"] not in ids:return False
    return True
def accepts(field,value):
    if field["type"]=="toggle":return type(value) is bool
    return field["type"]=="choice" and type(value) is str and value in {o["id"] for o in field["options"]}
def controls(m,saved,pin):
    previous=saved.get("values",{}) if type(saved) is dict and saved.get("pin")==pin else {}
    if type(previous) is not dict:previous={}
    return {f["id"]: previous[f["id"]] if f["id"] in previous and accepts(f,previous[f["id"]]) else f["default"]
            for f in m["view"]["fields"] if f["type"]!="note"}
