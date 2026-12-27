"""Owner-local management of just the subprocess trees started by Hub; no OS-wide enumeration."""
from pathlib import Path
import os,json,secrets,time,threading,subprocess,sys,re
LOCK=threading.RLock();ACTIVE={}
CHAT_ID=re.compile(r"chat-[a-f0-9]{8,32}\Z")
ID=re.compile(r"[a-f0-9]{48}\Z");UUID=re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}\Z")
class Interrupted(Exception):pass
def session_ids():
 import wb_cli
 try:
  p=wb_cli.host_state_file("sessions.json")
  if p.stat().st_size>520000:return []
  data=json.loads(p.read_text(encoding="utf8"));values=data["sessions"]
  if type(values) is not list:return []
  return list(dict.fromkeys(x for x in reversed(values[-200:]) if type(x) is str and UUID.fullmatch(x)))[:100]
 except (OSError,ValueError,KeyError,TypeError):return []
def snapshot():
 with LOCK:items=[{"id":i,"model":r["model"],"chat_id":r.get("chat_id",""),"cli_session_id":r.get("cli_session_id",""),"elapsed_s":max(0,int(time.monotonic()-r["started"])),"preview":r.get("preview","")} for i,r in ACTIVE.items()]
 return {"runs":items,"sessions":[{"id":i} for i in session_ids()]}
def interrupt(id,chat_id=None):
 if type(id) is not str or not ID.fullmatch(id):raise ValueError("Invalid run")
 if chat_id is not None and (type(chat_id) is not str or not CHAT_ID.fullmatch(chat_id)):raise ValueError("Invalid chat")
 import win32job
 with LOCK:
  r=ACTIVE.get(id)
  if not r or (chat_id is not None and r.get("chat_id")!=chat_id):return False
  r["interrupted"]=True;win32job.TerminateJobObject(r["job"],72);return True
def interrupt_chat(chat_id):
 if not isinstance(chat_id,str) or not CHAT_ID.fullmatch(chat_id):return False
 with LOCK:owned=[i for i,r in ACTIVE.items() if r.get("chat_id")==chat_id]
 result=False
 for i in owned:result=interrupt(i,chat_id) or result
 return result
def preview_text(data):
 # Only API-visible text deltas. No chain of thought, tool data, arguments, prompts, stderr
 # or generic recursive JSON search; unknown protocols return no preview.
 if type(data) is not dict or data.get("type")!="stream_event":return ""
 ev=data.get("event")
 if type(ev) is not dict or ev.get("type")!="content_block_delta":return ""
 d=ev.get("delta")
 if type(d) is not dict or d.get("type")!="text_delta" or type(d.get("text")) is not str:return ""
 text="".join(ch for ch in d["text"][:2000] if ch in "\n\t" or ord(ch)>=32)
 return re.sub(r"(?i)(?:sk[-_]|ghp_|github_pat_|bearer\s+)[a-z0-9_./+=-]{8,}","[hidden]",text)

def run(cmd,cwd,env,timeout,*,chat_id=""):
 import win32api,win32job,win32con
 worker=Path(__file__).with_name("wb_run_worker.py")
 if worker.resolve()!=worker or worker.stat().st_nlink!=1:raise OSError("Invalid CLI task worker")
 python=Path(sys.executable)
 if python.name.lower()=="pythonw.exe":python=python.with_name("python.exe")
 cmd=list(map(str,cmd));model=cmd[cmd.index("--model")+1];model=model if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9:._/-]{0,159}",model) else ""
 if type(chat_id) is not str or (chat_id and not CHAT_ID.fullmatch(chat_id)):raise ValueError("Invalid chat")
 cli_sid=""
 for flag in ("--session-id","--resume"):
  if flag in cmd[:-3]:
   v=cmd[cmd.index(flag)+1];cli_sid=v if UUID.fullmatch(v) else ""
 raw=(json.dumps({"args":cmd[1:]},ensure_ascii=True,separators=(",",":"))+"\n").encode("ascii")
 if len(raw)>=720000:raise ValueError("Prompt exceeds CLI transport limit")
 key=secrets.token_hex(24);job=None;proc=None;r=None
 try:
  job=win32job.CreateJobObject(None,"");lim=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation);lim["BasicLimitInformation"]["LimitFlags"]|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
  win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,lim)
  proc=subprocess.Popen([str(python),"-I","-B","-X","utf8",str(worker),cmd[0]],cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
  ph=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,proc.pid)
  try:win32job.AssignProcessToJobObject(job,ph)
  finally:ph.Close()
  r={"job":job,"started":time.monotonic(),"model":model,"chat_id":chat_id,"cli_session_id":cli_sid,"interrupted":False,"preview":"","seen_delta":False}
  with LOCK:
   if len(ACTIVE)>=12:raise ValueError("Too many simultaneous Hub CLI requests")
   ACTIVE[key]=r
  # Only now may the worker spawn the official CLI, already inside our job.
  output=[bytearray(),bytearray()];oversize=threading.Event()
  def collect(stream,side,budget):
   try:
    while True:
     line=stream.readline(131072)
     if not line:break
     if len(output[side])+len(line)>budget:
      oversize.set();win32job.TerminateJobObject(job,73);break
     output[side].extend(line)
     if side==0 and "--include-partial-messages" in cmd[:-3]:
      try:record=json.loads(line)
      except (ValueError,UnicodeError):continue
      delta=preview_text(record)
      if delta:
       with LOCK:r["preview"]=(r["preview"]+delta)[-2500:]
   except (OSError,ValueError):pass
  readers=[threading.Thread(target=collect,args=(proc.stdout,0,16*1024*1024),daemon=True),threading.Thread(target=collect,args=(proc.stderr,1,512*1024),daemon=True)]
  for th in readers:th.start()
  try:
   proc.stdin.write(raw);proc.stdin.close();proc.wait(timeout=max(10,int(timeout or 300)))
  finally:
   if proc.poll() is None:
    try:win32job.TerminateJobObject(job,74)
    except OSError:pass
   for th in readers:th.join(timeout=3)
  if oversize.is_set():raise ValueError("CLI output exceeded the bounded transport")
  out,err=output

  if r["interrupted"]:raise Interrupted("This Hub request was stopped")
  return (out or b"").decode("utf8","replace"),(err or b"").decode("utf8","replace")
 finally:
  with LOCK:ACTIVE.pop(key,None)
  if job is not None:job.Close()
  if proc is not None:
   try:
    if proc.poll() is None:proc.kill()
    proc.wait(timeout=2)
   except (OSError,subprocess.SubprocessError):pass
   for f in (proc.stdin,proc.stdout,proc.stderr):
    if f:
     try:f.close()
     except OSError:pass

