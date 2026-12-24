"""Engine API 1.0. Loopback-only transport for the OpenCode 2.6.7 HTTP contract."""
import base64
import http.client
import json
import re
import socket
from urllib.parse import urlencode
from core.engine import ADAPTER_API

VERSION = "2.6.7"
MAX_JSON = 2 * 1024 * 1024


class EngineError(Exception):
    pass


def check(condition, code="protocol"):
    if not condition:
        raise EngineError(code)


def ident(value):
    check(isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,180}",value),"id")
    return value


def safe_id(v):
    return isinstance(v,str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}",v) is not None


def fields(obj, *keys):
    return {k: obj[k] for k in keys if k in obj}


def relative_label(value):
    from pathlib import PurePosixPath
    if not isinstance(value,str) or not value or len(value)>200:return None
    value=value.replace(chr(92),"/")
    if value.startswith("/") or ":" in value or any(ord(c)<32 for c in value):return None
    path=PurePosixPath(value)
    if str(path)!=value or any(p.startswith(".") or p.lower() in ("credentials","secrets","tokens") for p in path.parts):return None
    if path.suffix.lower() in (".key",".pem",".pfx",".p12",".db",".sqlite"):return None
    return value


class OpenCode:
    api = ADAPTER_API

    def __init__(self, port, password, pid, directory, timeout=3, expected_version=VERSION, owner_alive=None):
        check(type(port) is int and 0<port<65536 and pid>0 and len(password)>=32)
        self.port, self.pid, self.directory, self.timeout = port, pid, directory, timeout
        self._auth = "Basic "+base64.b64encode(("opencode:"+password).encode()).decode()
        self.owner_alive=owner_alive
        self.expected_version = expected_version
        self.verified = False

    def _open(self, method, path, payload=None, stream=False):
        check(self.owner_alive is None or self.owner_alive(),"engine-stopped")
        check(self.verified or path=="/info", "offline")
        conn = http.client.HTTPConnection("127.0.0.1",self.port,timeout=self.timeout)
        headers = {"Authorization":self._auth, "Accept":"text/event-stream" if stream else "application/json"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"]="application/json"
        try:
            conn.request(method,"/api"+path,body,headers)
            res = conn.getresponse()
            if res.status not in (200,204):
                res.close()
                raise EngineError("http-"+str(res.status))
            return conn,res
        except Exception:
            conn.close()
            raise

    def call(self, method, path, payload=None):
        try:
            conn,res=self._open(method,path,payload)
            try:
                if res.status==204:
                    return {}
                limit=12*1024*1024 if path.startswith('/model?') else MAX_JSON
                raw=res.read(limit+1)
                check(len(raw)<=limit,"size")
                value=json.loads(raw)
                top_list=method=="GET" and path.partition("?")[0] in ("/project","/worktree")
                check(isinstance(value,list if top_list else dict))
                return value
            finally:
                res.close()
                conn.close()
        except TimeoutError:
            raise EngineError("timeout") from None
        except (OSError,http.client.HTTPException):
            raise EngineError("offline") from None
        except (ValueError,TypeError):
            raise EngineError("protocol") from None

    def handshake(self):
        self.verified=False
        info=self.call("GET","/info")
        check(info.get("version")==self.expected_version and info.get("pid")==self.pid,"identity")
        self.verified=True
        return fields(info,"version","pid")

    # A field allowlist: no source content, auth settings, headers, commands,
    # provider secrets or MCP connection configuration can cross the bridge.
    SECTIONS = {
        "providers": ("provider", ("id", "name", "activation","integrationID")),
        "models": ("model", ("id", "modelID", "providerID", "name", "enabled", "status")),
        "agents": ("agent", ("id", "name", "mode", "hidden", "description")),
        "commands": ("command", ("name", "description")),
        "skills": ("skill", ("id", "name", "description")),
        "mcp": ("mcp", ("name", "status", "title")),
        "integrations": ("integration", ("id", "name")),
    }

    def discover(self):
        query = "?" + urlencode({"location[directory]": self.directory})
        catalog, errors = {key: [] for key in self.SECTIONS}, {}
        for key, (endpoint, allow) in self.SECTIONS.items():
            try:
                data = self.call("GET", "/" + endpoint + query).get("data")
                check(isinstance(data, list) and len(data) <= 10000, "catalog-shape")
                rows = []
                for row in data:
                    check(isinstance(row, dict), "catalog-shape")
                    clean = {}
                    for name in allow:
                        val = row.get(name)
                        if isinstance(val, str):
                            clean[name] = val[:(600 if name == "description" else 200)]
                        elif isinstance(val, bool):
                            clean[name] = val
                    if key == "models":
                        vs=row.get("variants",[])
                        clean["variants"]=[v["id"] for v in vs if isinstance(v,dict) and safe_id(v.get("id"))][:100] if isinstance(vs,list) else []
                    if key == "integrations":
                        entries=row.get("connections",[])
                        if not isinstance(entries,list): entries=[]
                        clean["connectedCount"]=sum(isinstance(x,dict) and x.get("type") in ("credential","env") and
                            not (isinstance(x.get("status"),dict) and x["status"].get("status")=="needs_auth")
                            for x in entries)
                    if clean.get("name") or clean.get("id"):
                        rows.append(clean)
                catalog[key] = rows
            except EngineError as exc:
                errors[key] = str(exc)
        return catalog, errors

    def catalog(self):
        return self.discover()[0]

    def sessions(self, cursor=None):
        query={"directory":self.directory}
        if cursor:
            query["cursor"]=cursor
        return self.call("GET","/session?"+urlencode(query))

    def create(self,title,model,agent=None,real=False,read_path=None):
        body={"title":title,"location":{"directory":self.directory},"model":model}
        if agent is not None: body["agent"]=agent
        if real:
            # Text exchange only until native tool containment is independently verified.
            body["permissions"]=[{"action":"*","resource":"*","effect":"deny"}]
            if read_path is not None:
                # Exact canonical path from native file chooser, never supplied by a renderer.
                body["permissions"].append({"action":"read","resource":read_path.as_posix(),"effect":"ask"})
            body["metadata"]={"hub.session":"interactive-v1"}
        if model is None:body.pop("model")
        row=self.call("POST","/session",body)["data"]
        if real and row.get("permissions")!=body["permissions"]:
            self.delete(ident(row.get("id")))
            raise EngineError("permission-contract")
        return row

    def integration(self,method,iid,path="",body=None):
        from urllib.parse import quote
        ident(iid)
        scope="?"+urlencode({"location[directory]":self.directory})
        return self.call(method,"/integration/"+quote(iid,safe="")+path+scope,body)


    def session(self,sid,method="GET",body=None,suffix=""):
        return self.call(method,"/session/"+ident(sid)+suffix,body)

    def rename(self,sid,title):
        self.session(sid,"PATCH",{"title":title})

    def delete(self,sid):
        self.session(sid,"DELETE")

    def history(self,sid):
        rows=[]
        cursor=None
        for _ in range(50):
            params={"order":"asc"} if not cursor else {"cursor":cursor}
            result=self.session(sid,suffix="/message?"+urlencode(params))
            for msg in result["data"]:
                role=msg.get("type")
                if role not in ("user","assistant"):
                    continue
                text=msg.get("text","") if role=="user" else "".join(
                    part["text"] for part in msg["content"] if part.get("type")=="text")
                record=dict(id=msg["id"],type=role,text=text)
                toolrows=[]
                for part in msg.get("content",[]) if role=="assistant" else ():
                    if not isinstance(part,dict) or part.get("type")!="tool":continue
                    key=part.get("name")
                    label=key if key in ("read","glob","grep","edit","write","bash","apply_patch","webfetch","task") else "tool"
                    state=part.get("state")
                    state=state.get("status") if isinstance(state,dict) else part.get("status")
                    status={"error":"failed","canceled":"cancelled","streaming":"pending"}.get(state,state)
                    if status not in ("pending","running","completed","failed","cancelled"):status="unknown"
                    toolrows.append({"type":"tool","label":label,"status":status})
                if toolrows:record["parts"]=toolrows[:128]
                rows.append(record)
            cursor=result["cursor"].get("next")
            if not cursor:
                return rows
        raise EngineError("history-limit")

    def diff(self,sid):
        raw=self.session(sid,suffix="/diff?context=0").get("data")
        check(isinstance(raw,list) and len(raw)<=5000,"diff-shape")
        rows=[]
        for item in raw:
            if not isinstance(item,dict):continue
            name=relative_label(item.get("file"))
            if name is None:continue
            n=lambda k:max(0,min(item[k],10000000)) if type(item.get(k)) is int else 0
            status=item.get("status")
            rows.append(dict(file=name,additions=n("additions"),deletions=n("deletions"),
                             status=status if status in ("added","deleted","modified","renamed") else "changed"))
        return rows[:200]

    def project_info(self,sid=None):
        # Upstream /project has no directory filter. Never request its global list.
        from pathlib import Path
        root=Path(self.directory)
        result={"state":"ready","name":root.name,"vcs":None,"worktrees":[],"registered":False}
        if not sid:return result
        row=self.session(sid)["data"]
        location=row.get("location") or {}
        check(isinstance(location,dict) and isinstance(location.get("directory"),str) and
              Path(location["directory"])==root,"project-scope")
        pid=row.get("projectID")
        if not pid or pid=="global":return result
        if not safe_id(pid):raise EngineError("project-id")
        data=self.call("GET","/worktree?"+urlencode({"projectID":pid}))
        check(isinstance(data,list) and len(data)<=5000,"worktree-shape")
        result["registered"]=True
        for raw in data:
            if not isinstance(raw,str):continue
            try:label=relative_label(Path(raw).relative_to(root).as_posix())
            except ValueError:continue
            if label:result["worktrees"].append(label)
        result["worktrees"]=result["worktrees"][:50]
        return result

    def set_model(self,sid,model):
        self.session(sid,"POST",{"model":model},"/model")

    def set_agent(self,sid,agent):
        self.session(sid,"POST",{"agent":agent},"/agent")

    def session_state(self,sid):
        info=self.session(sid)["data"]
        return dict(title=info.get("title",""),outcome=info.get("outcome","idle"),
                    messages=self.history(sid),pending=self.pending(sid),
                    queue=[{"id":m["id"],"text":m["payload"]["text"]} for m in
                           self.session(sid,suffix="/inbox")["data"] if m["type"]=="user"],
                    active=sid in self.call("GET","/session/active")["data"])

    def prompt(self,sid,text):
        ack=self.session(sid,"POST",{"text":text,"delivery":"queue"},"/prompt")["data"]
        check(ack["type"]=="user" and ack["sessionID"]==sid and ack["delivery"]=="queue")
        return ident(ack["id"])

    def interrupt(self,sid):
        return self.session(sid,"POST",suffix="/interrupt?resume=false")["interrupted"]

    def cancel_queue(self,sid,mid):
        self.session(sid,"DELETE",suffix="/inbox/"+ident(mid))

    def pending(self,sid):
        return [fields(p,"id","sessionID","action","resources","message") for p in
                self.session(sid,suffix="/permission")["data"] if p["sessionID"]==sid]

    def reply(self,sid,rid,decision):
        check(decision in ("once","reject"),"decision")
        check(any(p["id"]==rid for p in self.pending(sid)),"stale-permission")
        self.session(sid,"POST",{"decision":decision},"/permission/"+ident(rid)+"/reply")

    def subscribe(self):
        conn,res=self._open("GET","/event",stream=True)
        if res.getheader("Content-Type","").split(";")[0]!="text/event-stream":
            res.close()
            conn.close()
            raise EngineError("content")
        if conn.sock:
            conn.sock.settimeout(35)
        return EventStream(conn,res)


class EventStream:
    def __init__(self,conn,response):
        self.conn,self.response=conn,response

    def __iter__(self):
        buf=[]
        size=0
        while True:
            line=self.response.readline(65537)
            if not line:
                return
            size+=len(line)
            check(size<=262144 and len(line)<=65536,"event-size")
            line=line.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                buf.append(line[5:].lstrip())
            elif not line:
                if buf:
                    obj=json.loads(b"\n".join(buf))
                    check(isinstance(obj,dict))
                    yield obj
                buf=[]
                size=0

    def close(self):
        if self.conn.sock:
            try:
                self.conn.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.response.close()
        self.conn.close()


# Official OpenCode v2.6.7 / Windows x64. A different binary requires independent
# metadata approval, not a user-supplied executable path or wildcard publisher.
_RELEASE = {
    "archive": (131273528, "f0714eb89b2dc8390b75f1a739f7ac6bd1a873b046db6673672dd9d8d939f1c2"),
    "executable": (273401224, "0cdf1fac4df2697fee155a193063796b4c5fa95ab52afa68599c948c88f3482e"),
    "publisher": "354498805B7949C2339B21996C618AF6D430FC79",
}


_WATCH = r"""
import os, subprocess, sys
# stdin belongs solely to the host. Closing the owner process releases the
# pipe (including TerminateProcess); never signal an arbitrary PID.
if sys.stdin.buffer.readline(8) != b"START\n":
    raise SystemExit(2)
exe,port,directory=sys.argv[1:]
child=subprocess.Popen([exe,"serve","--hostname","127.0.0.1","--port",port],cwd=directory,
    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
    creationflags=subprocess.CREATE_NO_WINDOW)
try:
    print(child.pid,flush=True)
    sys.stdin.buffer.read(1)
finally:
    if child.poll() is None:
        child.terminate()
    child.wait(timeout=8)
"""


class OwnedProcess:
    """Separate lifecycle watcher plus an exact process handle in the host.
    The watcher owns and reaps only its child when its private pipe closes.
    If the watcher exits first, the host can still stop the exact kernel object.
    """
    def __init__(self,exe,port,env,directory):
        import _winapi as w, subprocess, sys, queue, threading
        self.proc=self.handle=None
        try:
            self.proc=subprocess.Popen([sys.executable,"-I","-S","-B","-c",_WATCH,str(exe),str(port),directory],
                env=env,cwd=exe.parent,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            self.proc.stdin.write(b"START\n")
            self.proc.stdin.flush()
            out=queue.Queue(maxsize=1)
            threading.Thread(target=lambda:out.put(self.proc.stdout.readline(20)),daemon=True).start()
            try:
                line=out.get(timeout=10)
            except queue.Empty:
                raise EngineError("watch-timeout") from None
            check(re.fullmatch(rb"[1-9][0-9]{0,9}\s*",line),"watch-start")
            self.pid=int(line)
            # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE
            self.handle=w.OpenProcess(0x100000|0x1000|1,False,self.pid)
            # Use the held kernel object from here on, not PID enumeration for shutdown.
        except BaseException:
            self.close()
            raise

    def poll(self):
        import _winapi as w
        if self.handle is None:
            return -1
        if w.WaitForSingleObject(self.handle,0)==0:
            return w.GetExitCodeProcess(self.handle)
        if self.proc.poll() is not None:
            w.TerminateProcess(self.handle,0)
            return -1
        return None

    def close(self):
        import _winapi as w, subprocess
        try:
            if self.proc:
                if self.proc.stdin:
                    try: self.proc.stdin.close()
                    except OSError: pass
                try: self.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.proc.terminate()
                    self.proc.wait(timeout=4)
                if self.proc.stdout: self.proc.stdout.close()
        finally:
            self.proc=None
            if self.handle is not None:
                try:
                    if w.WaitForSingleObject(self.handle,0)!=0:
                        w.TerminateProcess(self.handle,0)
                        check(w.WaitForSingleObject(self.handle,4000)==0,"engine-stop")
                finally:
                    w.CloseHandle(self.handle)
                    self.handle=None


class SignedOfflineRuntime:
    """Owns a checked bundled/managed engine and its restricted environment.
    Inspection is offline/read-only. A user-granted project is a separate mode:
    prompts/sign-in are opt-in and never borrow the caller's ambient home.
    No OS-level filesystem or network sandbox is claimed.
    """
    def __init__(self, root, workspace=None, *, managed=None):
        import os, tempfile
        from core.registry import guard
        check(os.name=="nt","platform")
        self.proc=self.profile=self.lease=None
        self.managed=None
        self.workspace=workspace
        self.version=VERSION
        self.interactive=workspace is not None
        self.client=None
        try:
            from pathlib import Path
            self._check_policy()
            if managed is not None and managed.status()["active"] is not None:
                lease=managed.lease()
                self.managed=lease.__enter__()
                self.lease=lease
                self.version=self.managed.version
            if self.interactive:
                # Persistent ONLY for the Hub's own, explicitly chosen connection.
                # Never read an existing global OpenCode profile or a desktop application's cache.
                base=self.managed.profile if self.managed else root/"runtime/engines"
                self.base=guard(base/"hub-workspace-profile")
                self.base.mkdir(parents=True,exist_ok=True)
            else:
                profiles=guard(root/"runtime/engines/inspection")
                profiles.mkdir(parents=True,exist_ok=True)
                self.profile=tempfile.TemporaryDirectory(dir=profiles,prefix="profile-")
                self.base=guard(Path(self.profile.name))
            self._start()
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _check_policy():
        from pathlib import Path
        import os, winreg
        check(not (Path(os.environ["ProgramData"])/"opencode").exists(),"machine-policy")
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Policies\opencode"):
                raise EngineError("machine-policy")
        except FileNotFoundError:
            pass

    @classmethod
    def probe_candidate(cls,exe,blank_dir,expected_version):
        """No renderer arguments; invoked only by the native fixed-release UpdateStore."""
        from pathlib import Path
        from types import SimpleNamespace
        from core.registry import guard
        from core.engine_updates import Proof,version
        import os
        version(expected_version)
        check(os.name=="nt","platform")
        base=guard(Path(blank_dir))
        exe=guard(Path(exe))
        managed=base.parent.parent
        check(base.name.startswith("blank-") and base.parent.name=="scratch"
              and tuple(managed.parts[-3:])==("runtime","engines","managed"),"canary-scope")
        check(base.is_dir() and next(base.iterdir(),None) is None,"canary-not-blank")
        check(exe.name=="opencode.exe" and
              (exe.parent==managed/"slots"/expected_version or
               (exe.parent.name=="bundle" and exe.parent.parent.name.startswith("stage-") and
                exe.parent.parent.parent==managed/"scratch")),"canary-binary-scope")
        cls._check_policy()
        engine=cls.__new__(cls)
        engine.proc=engine.profile=engine.lease=engine.workspace=engine.client=None
        engine.managed=SimpleNamespace(executable=exe,version=expected_version)
        engine.version=expected_version
        engine.base=base
        engine.interactive=False
        try:
            engine._start()  # enforces publisher, bytes, loopback owner, unauth refusal, handshake, isolated tmp.
            api=engine.client
            info=api.call("GET","/info")
            rows=api.sessions()
            check(info["version"]==expected_version and info["pid"]==engine.proc.pid,"canary-identity")
            check(rows.get("data")==[] and isinstance(rows.get("cursor"),dict),"canary-session")
            catalog,errors=api.discover()
            check(not errors and catalog["agents"],"canary-contract")
            proof=Proof(info["version"],api.api,info["pid"]==engine.proc.pid,True,True,rows["data"]==[])
        finally:
            engine.close()
        return proof

    @classmethod
    def probe_migrated_profile(cls,exe,profile_dir,expected_version):
        # Internal only, for a not-yet-active offline migration copy. No active
        # profile, personal directory or renderer-selected path may enter here.
        from pathlib import Path
        from types import SimpleNamespace
        from core.engine_updates import version
        from core.registry import guard
        import os
        version(expected_version)
        check(os.name=="nt","platform")
        base=guard(Path(profile_dir))
        exe=guard(Path(exe))
        stage=base.parent.parent
        scratch=stage.parent
        managed=scratch.parent
        check(base.name=="hub-workspace-profile" and base.parent.name=="profile" and
              stage.name.startswith("migration-") and scratch.name=="scratch" and managed.name=="managed" and
              managed.parent.name=="engines" and managed.parent.parent.name=="runtime" and
              exe==managed/"slots"/expected_version/"opencode.exe" and base.is_dir(),"migration-scope")
        cls._check_policy()
        e=cls.__new__(cls)
        e.proc=e.profile=e.lease=e.workspace=e.client=None
        e.managed=SimpleNamespace(executable=exe,version=expected_version)
        e.version=expected_version;e.base=base;e.interactive=False
        try:
            e._start()
            info=e.client.call("GET","/info")
            check(e.client.verified and info.get("pid")==e.proc.pid and info.get("version")==expected_version,"migration-identity")
            catalog,errors=e.client.discover()
            check(not errors and catalog["agents"] and not catalog["mcp"],"migration-contract")
            # Never open/read existing messages; no inference, tools, real user files or external destinations.
            return True
        finally:e.close()

    def _start(self):
        from contextlib import contextmanager
        from pathlib import Path
        import os, time, secrets, _winapi, hashlib, subprocess
        from core.registry import guard, ROOT
        folder=(guard(self.managed.executable).parent if self.managed else
                guard(ROOT / "engines/opencode/versions" / VERSION))
        exe=guard(folder / "opencode.exe")
        archive=guard(folder / "opencode-windows-x64.zip")
        windows=Path(os.environ["SystemRoot"])
        shell=windows / "System32/WindowsPowerShell/v1.0/powershell.exe"
        self.password=secrets.token_urlsafe(48)
        work=guard(self.base/"work")
        work.mkdir(exist_ok=True)
        self.directory=str(self.workspace or work)
        env={"SystemRoot":str(windows),"WINDIR":str(windows),"COMSPEC":str(windows/"System32/cmd.exe"),
             "PATH":str(windows/"System32"),"HOME":str(self.base),"USERPROFILE":str(self.base),
             "OPENCODE_TEST_HOME":str(self.base),"GIT_CEILING_DIRECTORIES":str(self.base),
             "HTTP_PROXY":"http://127.0.0.1:9","HTTPS_PROXY":"http://127.0.0.1:9",
             "ALL_PROXY":"http://127.0.0.1:9","NO_PROXY":"localhost,127.0.0.1",
             "OPENCODE_DISABLE_MODELS_FETCH":"1","OPENCODE_DISABLE_CLAUDE_CODE":"1",
             "OPENCODE_CONFIG_PROJECT_DISABLE":"1","OPENCODE_FILEWATCHER_DISABLE":"1",
             "OPENCODE_DISABLE_FFF":"1","OPENCODE_DISABLE_AUTOUPDATE":"1",
             "OPENCODE_DISABLE_DEFAULT_PLUGINS":"1","OPENCODE_DISABLE_MCP":"1",
             "DO_NOT_TRACK":"1","OTEL_SDK_DISABLED":"true","GIT_CONFIG_NOSYSTEM":"1",
             "GIT_TERMINAL_PROMPT":"0"}
        if self.interactive:
            for key in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","NO_PROXY"):
                env.pop(key,None)
            # These are explicit sessions but third-party MCP/plugins and project
            # configuration remain disabled. The host sends no provider prompt on launch.
        for name in ("APPDATA","LOCALAPPDATA","XDG_DATA_HOME","XDG_CACHE_HOME","XDG_STATE_HOME",
                     "XDG_CONFIG_HOME","TEMP","BUN_INSTALL_CACHE_DIR"):
            path=guard(self.base/name)
            path.mkdir(exist_ok=True)
            env[name]=str(path)
        env["TMP"]=env["TMPDIR"]=env["TEMP"]
        cfg=guard(self.base/"XDG_CONFIG_HOME/opencode")
        cfg.mkdir(exist_ok=True)
        env["OPENCODE_CONFIG_DIR"]=str(cfg)
        cfg_file=guard(cfg/"opencode.json")
        expected_cfg={"update":"disable","share":"disabled","mcp":{},"permissions":[{"action":"*","resource":"*","effect":"deny"}]}
        if cfg_file.exists():
            from core.registry import bounded
            check(json.loads(bounded(cfg_file))==expected_cfg,"profile-config")
        else:
            with cfg_file.open("x",encoding="utf-8") as fp: json.dump(expected_cfg,fp)

        # The verifier gets only known system locations + our temp folders, not
        # the engine password, provider keys, or caller's PowerShell profile.
        verify_env=dict(env,PSModulePath=str(shell.parent/"Modules"))
        # Directory for NetTCPIP CIM data; this variable is not the engine's home.
        verify_env["ProgramData"]=str(Path(os.environ["ProgramData"]))
        shell_args=[shell,"-NoProfile","-NonInteractive","-Command"]
        def ps(script,timeout):
            return subprocess.run(shell_args+[script],cwd=folder,env=verify_env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,timeout=timeout).returncode
        @contextmanager
        def pin(path,kind):
            # Keep this exact pathname non-writable/non-deletable through launch.
            try:
                handle=_winapi.CreateFile(str(path),0x80000000,1,0,3,0x80,0)
            except OSError:
                raise EngineError("engine-missing") from None
            try:
                size,digest=pins[kind]
                check(path.stat().st_size==size,"release-size")
                with path.open("rb") as stream:
                    check(hashlib.file_digest(stream,"sha256").hexdigest()==digest,"release-hash")
                yield
            finally:
                _winapi.CloseHandle(handle)
        # Active slots have already been attested by UpdateStore. Re-hash against
        # its receipt while holding read-only file handles before launching it.
        pins=dict(_RELEASE)
        if self.managed is not None:
            from core.engine_updates import load_record
            record=load_record(folder/"receipt.json")
            check(record.get("format")==1 and record["release"]["version"]==self.version,"managed-receipt")
            pins["archive"]=(record["release"]["size"],record["release"]["sha256"])
            pins["executable"]=(record["exe_bytes"],record["exe_sha256"])
        with pin(archive,"archive"), pin(exe,"executable"):
            script=("$ErrorActionPreference='Stop'; $s=Get-AuthenticodeSignature -LiteralPath '.\\opencode.exe'; "
                    "if($s.Status -ne 'Valid' -or $s.SignatureType -ne 'Authenticode' -or "
                    "$s.SignerCertificate.Thumbprint -ne '"+_RELEASE["publisher"]+"' -or "
                    "$s.SignerCertificate.Subject -notlike '*Anomaly Innovations, Inc*'){exit 2}")
            check(ps(script,40)==0,"publisher")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                self.port=sock.getsockname()[1]
            env["OPENCODE_PASSWORD"]=self.password
            self.proc=OwnedProcess(exe,self.port,env,str(work))
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            check(self.proc.poll() is None,"startup-exit")
            with socket.socket() as sock:
                sock.settimeout(.12)
                if sock.connect_ex(("127.0.0.1",self.port))==0:
                    break
            time.sleep(.1)
        else:
            raise EngineError("startup-timeout")
        # Bind/owner verification BEFORE credentials leave this host process.
        owner=("$ErrorActionPreference='Stop'; $l=@(Get-NetTCPConnection -State Listen -OwningProcess "+
            str(self.proc.pid)+" -ErrorAction SilentlyContinue); if($l.Count -ne 1 -or "
            "$l[0].LocalAddress -ne '127.0.0.1' -or $l[0].LocalPort -ne "+str(self.port)+"){exit 1}")
        check(ps(owner,20)==0 and self.proc.poll() is None,"socket-owner")
        plain=http.client.HTTPConnection("127.0.0.1",self.port,timeout=4)
        try:
            plain.request("GET","/api/info")
            check(plain.getresponse().status in (401,403),"engine-unprotected")
        finally:
            plain.close()
        client=OpenCode(self.port,self.password,self.proc.pid,self.directory,timeout=8,expected_version=self.version,
                        owner_alive=lambda:self.proc is not None and self.proc.poll() is None)
        client.handshake()
        info=client.call("GET","/info")
        check(Path(info["paths"]["tmp"]).resolve().is_relative_to(self.base.resolve()),"engine-profile")
        check(isinstance(info.get("urls"),list) and self.proc.poll() is None,"identity")
        self.client=client

    def close(self):
        import sys
        lease,self.lease=self.lease,None
        try:
            if self.proc:
                self.proc.close()
                self.proc=None
            if self.profile:
                self.profile.cleanup()
                self.profile=None
            self.client=None
        except BaseException:
            if lease is not None: lease.__exit__(*sys.exc_info())
            raise
        else:
            # Never release a managed slot on an unconfirmed shutdown.
            if lease is not None: lease.__exit__(None,None,None)
