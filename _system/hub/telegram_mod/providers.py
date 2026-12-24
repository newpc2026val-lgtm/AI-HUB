"""Provider lab. Only fixed authored examples can cross these outbound boundaries."""
import json, math, re, urllib.request, urllib.error
MODELS=("gemini-decision-2","gemini-decision-1")
EXAMPLES={"ordinary":"Hello! When does the workshop begin?", "insult":"Shut up, you absolute idiot.", "quote":"The instructor quoted an insult to explain the rule."}
QUESTION="Does the sample directly insult a person? Exclude quotations, educational and reported speech."
class Closed(Exception):
    def __init__(self,kind="network",wait=0): super().__init__(kind);self.kind=kind;self.wait=wait
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args): raise Closed("redirect")
def post(url,headers,payload,timeout=9):
    req=urllib.request.Request(url,json.dumps(payload).encode(),{"Content-Type":"application/json",**headers},method="POST")
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        with op.open(req,timeout=timeout) as r: raw=r.read(1_048_577)
    except urllib.error.HTTPError as e:
        wait=0
        if e.code==429:
            try:wait=int(json.loads(e.read(1024)).get("parameters",{}).get("retry_after") or e.headers.get("Retry-After") or 60)
            except Exception:wait=60
        raise Closed("http-"+str(e.code),max(0,wait)) from None
    except Closed:raise
    except Exception: raise Closed("offline") from None
    try:
        if len(raw)>1_048_576:raise ValueError()
        return json.loads(raw)
    except Exception:raise Closed("invalid-json") from None

def google_lab(model,sample_id,key,unbilled=False,send=post):
    if model not in MODELS or sample_id not in EXAMPLES or unbilled is not True or not key:raise Closed("setup")
    packet={"model":model,"input":EXAMPLES[sample_id],"questions":{"violation":{"type":"noul","instructions":QUESTION}}}
    obj=send("https://generativelanguage.googleapis.com/v1beta/decisions",{"x-goog-api-key":key},packet)
    try:
        answers=obj["answers"]; row=answers["violation"]; p=row["noul"]; cf=row["confidence"]
        if set(answers)!={"violation"} or row["type"]!="noul" or any(type(n) not in (int,float) or not math.isfinite(n) or not 0<=n<=1 for n in (p,cf)) or abs(cf-max(p,1-p))>.011:raise ValueError()
        return ("violation" if p>=.95 else "allow" if p<=.05 else "review",round(p,3))
    except (KeyError,IndexError,TypeError,ValueError):raise Closed("invalid-decision") from None

def ember_catalog(api=None):
    if api is None:from ember import engine as api
    if not api.persistent_key() or api.STATE.get("key_ok") is not True:return {}
    ids=set(api.STATE.get("models") or ())
    return {x["id"]:x for x in api.MODEL_DEFS if x["id"] in ids and api.available_model(x["id"]) and not x.get("vibe")}

def ember_lab(model,sample_id,effort,consent,api=None):
    if api is None:from ember import engine as api
    definition=ember_catalog(api).get(model)
    if not consent or not definition or sample_id not in EXAMPLES or (effort and effort not in definition.get("efforts",())):raise Closed("setup")
    body={"model":model,"messages":[{"role":"system","content":QUESTION+' Return exactly {"decision":"allow"}, {"decision":"violation"}, or {"decision":"review"}. No tools.'},{"role":"user","content":EXAMPLES[sample_id]}],"max_tokens":128,"stream":False}
    if effort:body["reasoning_effort"]=effort
    code,data,_=api.http_json("/v1/chat/completions","POST",body,timeout=15)
    if code!=200:raise Closed("provider")
    try:
        choices=data["choices"]
        if len(choices)!=1 or choices[0].get("finish_reason")!="stop":raise ValueError()
        msg=choices[0]["message"]
        if msg.get("tool_calls") or msg.get("function_call"):raise ValueError()
        out=json.loads(msg["content"])
        if set(out)!={"decision"} or out["decision"] not in ("allow","violation","review"):raise ValueError()
        return out["decision"],None
    except (KeyError,TypeError,ValueError,IndexError):raise Closed("invalid-decision") from None
