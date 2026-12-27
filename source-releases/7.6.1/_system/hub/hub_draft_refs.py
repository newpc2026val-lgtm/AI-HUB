"""Private Windows draft receipts. Opaque IDs leave this local DPAPI vault; never read attachment contents here."""
import hashlib,json,os,re,secrets,threading,time,stat
from pathlib import Path
from hub_data_locations import UserLocations,_ordinary
MAX_VAULT=200000;MAX_RECORDS=256;TTL=365*86400
LOCK=threading.RLock();ID=re.compile(r"[a-f0-9]{40}\Z");SCOPE=re.compile(r"(?:home|chat:[a-zA-Z0-9_-]{1,120})\Z")
def _target(hub,scope,create=False):
 if os.name!="nt" or not isinstance(scope,str) or not SCOPE.fullmatch(scope):raise ValueError("Invalid draft")
 loc=UserLocations.discover();root=loc.private/"state"/"composer-references"
 _ordinary(root)
 if create:root.mkdir(parents=True,exist_ok=True)
 _ordinary(root,must_exist=True)
 ident="AI Sync Hub private draft v1\0"+str(getattr(hub,"profile","") or "")+"\0"+str(getattr(hub.paths,"data",""))+"\0"+scope
 entropy=hashlib.sha256(ident.encode("utf-8")).digest();f=root/(entropy.hex()+".dpapi")
 if f.is_symlink() or f.exists() and (f.lstat().st_file_attributes&0x400):raise ValueError("Invalid draft file")
 if f.exists() and (not f.is_file() or f.stat().st_nlink!=1 or f.stat().st_size>MAX_VAULT):raise ValueError("Invalid draft record")
 return f,entropy
def read(f,entropy):
 if not f.exists():return {}
 import win32crypt
 raw=win32crypt.CryptUnprotectData(f.read_bytes(),entropy,None,None,0x01)[1]
 if len(raw)>MAX_VAULT:raise ValueError("Draft record too large")
 doc=json.loads(raw)
 return doc if type(doc) is dict else {}
def _is_current(v,now):
 return type(v) is list and len(v)==2 and type(v[0]) is str and len(v[0])<=2000 and type(v[1]) is int and 0<=now-v[1]<TTL
def store(f,entropy,data):
 import win32crypt
 # The maximum applies to the encrypted file actually reopened by read().
 # Prioritize the passed ordering (newly granted first, then newest previous).
 keep={}
 for k,v in data.items():
  if len(keep)>=MAX_RECORDS:break
  candidate={**keep,k:v}
  if len(json.dumps(candidate,ensure_ascii=False,separators=(",",":")).encode("utf-8"))>MAX_VAULT-4096:continue
  keep[k]=v
 while True:
  raw=json.dumps(keep,ensure_ascii=False,separators=(",",":")).encode("utf-8")
  b=win32crypt.CryptProtectData(raw,"AI Sync Hub private draft",entropy,None,None,0x01)
  if len(b)<=MAX_VAULT:break
  if not keep:raise ValueError("DPAPI overhead too large")
  keep.pop(next(reversed(keep)))
 tmp=f.parent/(".draft-"+secrets.token_hex(12)+".tmp")
 try:
  with tmp.open("xb") as o:o.write(b);o.flush();os.fsync(o.fileno())
  os.replace(tmp,f)
 finally:
  try:tmp.unlink(missing_ok=True)
  except OSError:pass
 return set(keep)
def _drivefile(name):
 if not isinstance(name,str) or not re.match(r"^[A-Za-z]:[\\/]",name) or len(name)>2000 or any(ord(c)<32 or c=='"' for c in name):return False
 import ctypes
 return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(name[:2]+"\\")) == 3
def grant(hub,scope,items):
 """Native selections only. Callers supply paths originating from a real OS picker or drop, never HTTP text."""
 if not SCOPE.fullmatch(scope or "") or not items:return items
 try:
  with LOCK:
   f,entropy=_target(hub,scope,True);now=int(time.time());all=read(f,entropy)
   keep={k:v for k,v in all.items() if ID.fullmatch(k) and _is_current(v,now)}
   result=[];fresh={}
   for index,original in enumerate(items):
    row=dict(original);p=row.get("path")
    if index<64 and _drivefile(p):
     id=next((k for k,v in {**keep,**fresh}.items() if v[0]==p),None) or secrets.token_hex(20);fresh[id]=[p,now];row["receipt"]=id
    result.append(row)
   retained=store(f,entropy,{**fresh,**{k:v for k,v in sorted(keep.items(),key=lambda kv:kv[1][1],reverse=True) if k not in fresh}})
   for row in result:
    if row.get("receipt") not in retained:row.pop("receipt",None)
   return result
 except Exception:return items    # No plaintext fallback; reselect from disk remains available.
def resolve(hub,scope,ids):
 if type(ids) is not list or len(ids)>64 or any(type(x) is not str or not ID.fullmatch(x) for x in ids):raise ValueError("Invalid draft receipts")
 try:
  with LOCK:
   f,entropy=_target(hub,scope);data=read(f,entropy)
   result=[]
   for k in ids:
    row=data.get(k)
    if not _is_current(row,int(time.time())) or not _drivefile(row[0]):continue
    path=Path(row[0])
    try:
     _ordinary(path.parent,must_exist=True);st=path.lstat();present=stat.S_ISREG(st.st_mode) and not st.st_file_attributes&0x400
    except (OSError,ValueError):present=False
    result.append({"receipt":k,"available":present,**({"path":str(path)} if present else {})})
   return result
 except Exception:return []
