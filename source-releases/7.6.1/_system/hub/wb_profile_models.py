"""Hub-owned official project model definitions. No secret entry/storage or HTTP at save/list."""
from __future__ import annotations
from pathlib import Path
from contextlib import contextmanager
import hashlib,json,os,re,tempfile,threading
from urllib.parse import urlsplit
LOCK=threading.RLock()
KEYS={"id","name","url","api","key_env","max_input","max_output","tools","images"}
def _valid(m):
 if type(m) is not dict or set(m)!=KEYS:raise ValueError("Invalid model fields")
 i=m["id"]
 if type(i) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}",i) or ".." in i or i.lower().startswith(("hub-byok","sk-","ghp_","github_","eyj")):raise ValueError("Invalid ID")
 n=m["name"];url=m["url"];key=m["key_env"]
 if type(n) is not str or not 1<=len(n)<=80 or not n.strip() or any(ord(c)<32 for c in n) or re.search(r"(?i)(?:bearer\s|sk-[a-z0-9_-]{10,}|https?://|[<>{}])",n):raise ValueError("Invalid name")
 if type(url) is not str or len(url)>350 or not url.isascii() or re.search(r"[\s\\%?#@$\"'<>]",url):raise ValueError("Invalid endpoint")
 u=urlsplit(url)
 if u.scheme!="https" or not u.hostname or u.username or u.password or u.port not in (None,443) or u.query or u.fragment:raise ValueError("HTTPS endpoint required")
 host=u.hostname.lower()
 if "." not in host or not re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*",host) or host.endswith((".localhost",".local",".internal",".test",".invalid",".onion")) or not re.fullmatch(r"/[A-Za-z0-9._~/-]{0,180}",u.path or "/") or ".." in u.path or "//" in u.path:raise ValueError("Invalid endpoint host or path")
 if m["api"] not in ("chat-completions","openai-responses","tencent-aihub"):raise ValueError("Unsupported protocol")
 if m["api"] in ("chat-completions","tencent-aihub") and not u.path.rstrip("/").endswith("/chat/completions"):raise ValueError("Full chat completions endpoint required")
 if m["api"]=="openai-responses" and u.path.rstrip("/").endswith(("/chat/completions","/responses")):raise ValueError("Responses uses a base URL")
 if type(key) is not str or (key and not re.fullmatch(r"AI_SYNC_HUB_PROVIDER_[A-Z][A-Z0-9_]{0,39}_KEY",key)):raise ValueError("Only a dedicated environment variable name is accepted")
 for k,lo,hi in (("max_input",1024,128000000),("max_output",1,1000000)):
  if type(m[k]) is not int or not lo<=m[k]<=hi:raise ValueError("Invalid token limit")
 if m["max_output"]>m["max_input"] or type(m["tools"]) is not bool or type(m["images"]) is not bool:raise ValueError("Invalid capabilities")
 return {k:m[k] for k in sorted(KEYS)}
def inventory(rows):
 if type(rows) is not list or len(rows)>32:raise ValueError("Invalid provider inventory")
 out=[_valid(m) for m in rows];bindings={}
 if len({m["id"].casefold() for m in out})!=len(out):raise ValueError("Duplicate models")
 for m in out:
  if not m["key_env"]:continue
  k=m["key_env"];host=urlsplit(m["url"]).hostname
  if bindings.setdefault(k,host)!=host:raise ValueError("Use a distinct environment variable for each host")
 return out
def models():
 import wb_cli
 p=wb_cli.host_state_file("providers.json")
 if not p.exists():return []
 try:
  if p.stat().st_size>35000:raise ValueError("Oversized provider inventory")
  from wb_preferences import _unique
  j=json.loads(p.read_text(encoding="utf8"),object_pairs_hook=_unique)
  if type(j) is not dict or type(j.get("schema")) is not int or j["schema"]!=1 or set(j)!={"schema","providers"}:raise ValueError("Invalid inventory")
  return inventory(j["providers"])
 except (UnicodeError,ValueError,TypeError,AttributeError,KeyError) as ex:raise ValueError("Invalid Hub provider inventory; no change was made") from ex
def save(payload):
 import wb_cli
 with LOCK:
  rows=models();by={m["id"].lower():m for m in rows}
  if type(payload) is not dict:raise ValueError("Invalid provider operation")
  if set(payload)=={"op","model"} and payload["op"]=="save":
   m=_valid(payload["model"]);prior=by.get(m["id"].lower())
   if prior and prior["id"]!=m["id"]:raise ValueError("ID case conflict")
   if m["key_env"] and any(x["key_env"]==m["key_env"] and urlsplit(x["url"]).hostname!=urlsplit(m["url"]).hostname for x in rows):raise ValueError("Use a different environment variable for a different provider")
   if not prior and len(rows)>=32:raise ValueError("Maximum 32 profiles")
   by[m["id"].lower()]=m
  elif set(payload)=={"op","id","confirm"} and payload["op"]=="remove" and payload["confirm"] is True and type(payload["id"]) is str:
   if payload["id"].lower() not in by:raise ValueError("Unknown provider model")
   del by[payload["id"].lower()]
  else:raise ValueError("Invalid provider operation")
  rows=inventory(list(by.values()));wb_cli._write_state(wb_cli.host_state_file("providers.json"),{"schema":1,"providers":rows});wb_cli._forget_catalog();return rows
def vendor_entry(m):
 m=_valid(m);r={"id":m["id"],"name":m["name"],"url":m["url"],"maxInputTokens":m["max_input"],"maxOutputTokens":m["max_output"],"supportsToolCall":m["tools"],"supportsImages":m["images"]}
 if m["key_env"]:r["apiKey"]=chr(36)+"{"+m["key_env"]+"}"
 if m["api"]=="openai-responses":r["api"]="openai-responses"
 if m["api"]=="tencent-aihub":r["provider"]="tencent-aihub"
 return r
@contextmanager
def workspace(rows,*,stable=False):
 import wb_cli,hub_storage
 base=hub_storage.folder(Path(wb_cli._workdir())/"profile-model-stages")
 if stable:
  # Stable project for native --resume. It is private, contains only an env
  # reference and is never installed in, or written to, a user's workspace.
  assert len(rows)==1
  name="model-"+hashlib.sha256(rows[0]["id"].encode("utf8")).hexdigest()[:24]
  root=hub_storage.folder(hub_storage.checked(base,Path(name)))
  target=hub_storage.folder(hub_storage.checked(root,Path(".codebuddy")))
  path=hub_storage.checked(target,Path("models.json"))
  receipt=hub_storage.checked(target,Path("hub-projection.sha256"))
  raw=json.dumps({"models":[vendor_entry(rows[0])]},ensure_ascii=True,separators=(",",":")).encode("utf8")
  digest=hashlib.sha256(raw).hexdigest()
  with LOCK:
   exists=os.path.lexists(path);mark=os.path.lexists(receipt)
   if exists!=mark:raise ValueError("Incomplete private model projection; existing files preserved")
   old=None
   if exists:
    if path.stat().st_size>5000 or receipt.stat().st_size!=64:raise ValueError("Unexpected private projection; no replacement")
    old=receipt.read_text(encoding="ascii")
    if hashlib.sha256(path.read_bytes()).hexdigest()!=old:raise ValueError("Private projection was modified; no replacement")
   if old!=digest:
    for destination,content in ((path,raw),(receipt,digest.encode("ascii"))):
     with tempfile.NamedTemporaryFile(mode="wb",dir=target,prefix=".hub-",suffix=".tmp",delete=False) as f:
      tmp=Path(f.name);f.write(content);f.flush();os.fsync(f.fileno())
     try:os.replace(tmp,hub_storage.checked(target,Path(destination.name)))
     finally:tmp.unlink(missing_ok=True)
  yield str(root);return
 with tempfile.TemporaryDirectory(dir=base,prefix="catalog-") as td:
  work=Path(td);p=work/".codebuddy";p.mkdir();conf=p/"models.json"
  with conf.open("x",encoding="utf8") as out:json.dump({"models":[vendor_entry(r) for r in rows]},out,ensure_ascii=True)
  yield str(work)
def selected(mid):
 if not isinstance(mid,str) or not mid.startswith("custom-local:"):return None
 origin=mid.partition(":")[2]
 return next((r for r in models() if r["id"]==origin),None)

