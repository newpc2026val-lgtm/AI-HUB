"""Pure metadata reconciliation for the CodeBuddy text-model picker. No I/O.
The CLI is the authority at dispatch. Desktop metadata never proves entitlement.
"""
import re

# Allow common provider/model and provider:model names, but never a URL, an option,
# traversal, a custom provider registration, a secret-like value, or a raw config object.
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,95}(?:[/:][A-Za-z0-9][A-Za-z0-9_.+-]{0,95}){0,2}",re.ASCII)
def native_id(value):
    if not isinstance(value,str) or len(value)>160 or not _ID.fullmatch(value):return ""
    if ".." in value or value.lower().startswith(("custom-local:","custom-local/","custom:","custom/","sk-","bearer:","http:","https:")):return ""
    return value

def reported_cli_id(value):
    # This namespace belongs to the vendor CLI. Hub-synthesized gateway aliases
    # stay private and cannot pass as native models. Never inspect provider keys.
    if isinstance(value,str) and value.startswith("custom-local:"):
        tail=value[len("custom-local:"):]
        return value if len(value)<=160 and native_id(tail) and not tail.lower().startswith("hub-byok--") else ""
    return native_id(value)

def public_name(value, mid):
    return value.strip() if isinstance(value,str) and 0<len(value.strip())<=120 and all(c.isprintable() for c in value) else mid

def clean_entries(entries):
    if not isinstance(entries,(list,tuple)):return []
    seen=set();out=[]
    for item in entries[:4096]:
        if not isinstance(item,dict):continue
        mid=reported_cli_id(item.get("id"))
        if mid and mid not in seen:
            seen.add(mid);out.append({"id":mid,"name":public_name(item.get("name"),mid)})
    return out

def rows(state,desktop):
    state=state if isinstance(state,dict) else {}
    meta=state.get("catalog") or {}
    bundled=[i for i in (meta.get("bundled") or state.get("models") or []) if native_id(i)]
    advertised={e["id"]:e["name"] for e in clean_entries(meta.get("entries") or [])}
    blocked={s for s in meta.get("denied",[]) if reported_cli_id(s)}
    # Join exact IDs only. Never infer a paid model, free tier, alias or credit rate by name.
    refs={}
    for m in (desktop or []):
        if not isinstance(m,dict) or m.get("custom"):continue
        mid=native_id(m.get("id"))
        if mid and mid not in refs:refs[mid]=m
    resolved=[]
    for mid in dict.fromkeys([*advertised,*bundled,*refs]):
        ref=refs.get(mid) or {}; adv=mid in advertised
        source="reported" if adv else "bundled" if mid in bundled else "reference"
        if mid in blocked:source="rejected"
        possible=bool(state.get("found") and state.get("logged_in") is True and source in ("reported","bundled") and mid not in blocked)
        resolved.append({**ref,"id":mid,"name":advertised.get(mid) or public_name(ref.get("name"),mid),
                         "custom":False,"cli_custom":mid.startswith("custom-local:"),"catalog_source":source,"entitlement":"not_verified","cli_supported":True if adv and mid not in blocked else False if mid in blocked else None,
                         "usable":possible,"selection_id":mid})
    return resolved
