"""First-party Windows worker host. Keyless, fixed reference GETs; answers only use private stdio."""
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from core.registry import ROOT, bounded, guard, read_json

SLOT=ROOT/"engines/similarity/worker-31411-r1"
TREE="88bb2764f40b76a18e9e70d94cacdb8a8548130a7ba7bf1d4818dd2c351caecd"
COUNT=1322
SOURCE="https://lm.ikale.io/data/"
LIMIT=192*1024
PART=re.compile(r"shared_detector\.bin\.[a-f0-9]{16,64}\.(0|[1-9][0-9]{0,2})\.zst\Z")
class MissingRuntime(Exception):pass
class RefError(Exception):pass
class Offline(Exception):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
def public_get(path,limit,deadline):
    if path!="bundle.json" and (not path.startswith("chunks/") or not PART.fullmatch(path[7:])):raise RefError()
    req=urllib.request.Request(SOURCE+path,headers={"Cache-Control":"no-cache, no-store","Pragma":"no-cache",
        "Accept-Encoding":"identity","User-Agent":"AI-Sync-Hub/0.3 (model-similarity reference client)", "Accept":"application/json" if path=="bundle.json" else "application/octet-stream"},method="GET")
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
    try:
        with op.open(req,timeout=max(.1,min(8,deadline-time.monotonic()))) as r:
            if r.status!=200:raise Offline()
            sz=r.headers.get("Content-Length")
            if sz is not None and (not sz.isdecimal() or int(sz)>limit):raise RefError()
            parts=bytearray()
            while True:
                if time.monotonic()>deadline:raise Offline()
                b=r.read(min(65536,limit-len(parts)+1))
                if not b:break
                parts.extend(b)
                if len(parts)>limit:raise RefError()
            return bytes(parts)
    except (urllib.error.URLError,TimeoutError,OSError):raise Offline() from None

class ReferenceBroker:
    """Only Core selects URLs, from a fixed manifest. No arbitrary URL, POST, cookie, auth or proxy."""
    def __init__(self,op,*,_get=public_get):
        self.op=op;self._get=_get;self.seen=False;self.parts=[];self.pos=0;self.left=0;self.deadline=time.monotonic()+65
    def handle(self,kind):
        if kind=="manifest" and not self.seen:
            self.seen=True
            b=self._get("bundle.json",512*1024,min(self.deadline,time.monotonic()+12))
            try:
                m=read_json(b);f=m["files"]["shared_detector.bin"]
                names=f["parts"];cap=f["bytes"]
                if (m["schema"]!="lmfpd-data-v1" or m["detector_schema"]!="shared-detector-v2"
                    or type(names) is not list or not 1<=len(names)<=24 or type(cap) is not int or not 0<cap<=48*1024*1024
                    or any(type(x) is not str or not PART.fullmatch(x) or int(PART.fullmatch(x).group(1))!=i for i,x in enumerate(names))):
                    raise RefError()
                self.parts=names;self.left=cap
            except (ValueError,KeyError,TypeError,RecursionError):raise RefError() from None
            return "bundle.json",b
        if kind=="next" and self.op=="verify" and self.seen and self.pos<len(self.parts) and self.left>0:
            path="chunks/"+self.parts[self.pos];b=self._get(path,self.left,self.deadline)
            if len(b)>self.left:raise RefError()
            self.pos+=1;self.left-=len(b)
            return path,b
        raise RefError()

def verify_slot():
    """A modified, partial or substituted release cannot start. Do not repair it implicitly."""
    if os.name!="nt" or not SLOT.is_dir():raise MissingRuntime()
    try:
        entries=[]
        guard(SLOT)
        def walk(base,prefix):
            with os.scandir(base) as iterator:
                for item in iterator:
                    st=item.stat(follow_symlinks=False)
                    if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&1024:raise MissingRuntime()
                    rel=(prefix+"/"+item.name) if prefix else item.name
                    if stat.S_ISDIR(st.st_mode):
                        walk(item.path,rel);continue
                    if len(entries)>=COUNT or not stat.S_ISREG(st.st_mode) or st.st_size>75_000_000:raise MissingRuntime()
                    with open(item.path,"rb") as f:
                        info=os.fstat(f.fileno())
                        if info.st_nlink!=1 or info.st_size!=st.st_size or not stat.S_ISREG(info.st_mode):raise MissingRuntime()
                        h=hashlib.file_digest(f,"sha256").hexdigest()
                    entries.append((rel,info.st_size,h))
        walk(SLOT,"")
        lines=[n+"\0"+str(size)+"\0"+h+"\n" for n,size,h in sorted(entries)]
        if len(lines)!=COUNT or hashlib.sha256("".join(lines).encode()).hexdigest()!=TREE:raise MissingRuntime()
        worker=guard(ROOT/"core/similarity_worker.py")
        if hashlib.sha256(bounded(worker,100000)).hexdigest()!=WORKER_SHA:raise MissingRuntime()
        return guard(SLOT/"python.exe"),worker
    except (OSError,ValueError):raise MissingRuntime() from None

class WorkerTransport:
    def __init__(self,*,_broker=ReferenceBroker):
        exe,worker=verify_slot()
        windir=os.environ.get("SystemRoot",r"C:\Windows")
        env={"SystemRoot":windir,"WINDIR":windir,"PATH":str(Path(windir)/"System32"),"OPENBLAS_NUM_THREADS":"1",
             "OMP_NUM_THREADS":"1","USERPROFILE":str(SLOT/".no-profile"),"HOME":str(SLOT/".no-profile"),
             "LOCALAPPDATA":str(SLOT/".no-profile"),"APPDATA":str(SLOT/".no-profile"),"TMP":str(SLOT/".no-temp"),
             "TEMP":str(SLOT/".no-temp")}
        self._broker=_broker
        self.proc=subprocess.Popen([str(exe),"-I","-S","-B",str(worker)],cwd=str(SLOT),env=env,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,close_fds=True,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self._closed=False
        try:
            hello=self.request("health",{})
            if hello!={"protocol":"model-similarity@1","sdk":"0.3.0"}:raise MissingRuntime()
        except BaseException:
            self.close();raise MissingRuntime() from None

    def _exchange(self,op,payload):
        proc=self.proc;inp=proc.stdin;out=proc.stdout
        ident=secrets.token_hex(12)
        req=json.dumps({"id":ident,"op":op,"payload":payload},ensure_ascii=False,allow_nan=False,
                       separators=(",",":")).encode("utf8")
        if len(req)+1>LIMIT:return {"error":"input"}
        inp.write(req+b"\n");inp.flush();broker=self._broker(op)
        for i in range(27):
            data=out.readline(LIMIT+1)
            if not data.endswith(b"\n") or len(data)>LIMIT:raise RefError()
            obj=read_json(data)
            if type(obj) is dict and set(obj)=={"reference"} and i<25:
                try:
                    path,refs=broker.handle(obj["reference"])
                    hdr=json.dumps({"path":path,"size":len(refs)},separators=(",",":")).encode()
                    inp.write(hdr+b"\n");inp.write(refs)
                except Offline:inp.write(b'{"error":"offline"}\n')
                except (ValueError,RefError):inp.write(b'{"error":"reference"}\n')
                inp.flush();continue
            if (type(obj) is not dict or obj.get("id")!=ident or type(obj.get("ok")) is not bool):
                raise RefError()
            if obj["ok"] and set(obj)=={"id","ok","result"}:return obj["result"]
            if not obj["ok"] and set(obj)=={"id","ok","error"}:return {"error":obj["error"]}
            raise RefError()
        raise RefError()
    def request(self,op,payload):
        if self._closed or self.proc.poll() is not None:return {"error":"sdk"}
        box=[];done=threading.Event()
        def run():
            try:box.append(self._exchange(op,payload))
            except (OSError,ValueError,RefError,EOFError,RecursionError):
                box.append({"error":"reference"})
            finally:done.set()
        th=threading.Thread(target=run,daemon=True);th.start()
        if not done.wait(90):
            self.close();return {"error":"offline"}
        return box[0] if box else {"error":"internal"}
    def close(self):
        if self._closed:return
        self._closed=True;p=self.proc
        if p.poll() is None:
            try:p.kill();p.wait(3)
            except (OSError,subprocess.TimeoutExpired):pass
        for pipe in (p.stdin,p.stdout):
            try:pipe.close()
            except OSError:pass

WORKER_SHA='6497f09ba0f31f18d5291402d47cf9e4fa991b5cf104c34f5e3afa644d13cab2'
