"""Opt-in signed-binary check, never invoked by the UI or normal Verify.cmd."""
from pathlib import Path
import http.client
import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import secrets
import time
import json
import winreg

ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from core.opencode import OpenCode,VERSION,EngineError
from core.registry import guard

def require(ok,msg):
    if not ok:
        raise RuntimeError(msg)

folder=guard(ROOT/"engines/opencode/versions"/VERSION)
exe=guard(folder/"opencode.exe")
archive=guard(folder/"opencode-windows-x64.zip")
def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

require(archive.stat().st_size==131273528 and sha(archive)=="f0714eb89b2dc8390b75f1a739f7ac6bd1a873b046db6673672dd9d8d939f1c2","archive mismatch")
require(sha(exe)=="0cdf1fac4df2697fee155a193063796b4c5fa95ab52afa68599c948c88f3482e","executable mismatch")
windows=Path(os.environ["SystemRoot"])
shell=windows/"System32/WindowsPowerShell/v1.0/powershell.exe"
ps_env=dict(os.environ,PSModulePath=str(shell.parent/"Modules"))
verify=r'''$ErrorActionPreference='Stop'
$s=Get-AuthenticodeSignature -LiteralPath '.\opencode.exe'
if($s.Status -ne 'Valid' -or $s.SignatureType -ne 'Authenticode' -or $s.SignerCertificate.Thumbprint -ne '354498805B7949C2339B21996C618AF6D430FC79' -or $s.SignerCertificate.Subject -notlike '*Anomaly Innovations, Inc*'){exit 2}'''
report=subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",verify],env=ps_env,cwd=folder,capture_output=True,timeout=45,stdin=subprocess.DEVNULL)
if report.returncode!=0:
    print("signature check exit", report.returncode,report.stderr.decode(errors="replace")[:460])
    raise RuntimeError("publisher not verified")
print("Archive, EXE and Anomaly Innovations Authenticode pin verified",flush=True)
# Never override or read an existing machine policy.
require(not (Path(os.environ["ProgramData"])/"opencode").exists(),"machine scope present")
try:
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SOFTWARE\Policies\opencode"):
        raise RuntimeError("machine policy present")
except FileNotFoundError:
    pass

def probe(base):
    env={"SystemRoot":str(windows),"WINDIR":str(windows),"COMSPEC":str(windows/"System32/cmd.exe"),
         "PATH":str(windows/"System32"),"HOME":str(base),"USERPROFILE":str(base),"OPENCODE_TEST_HOME":str(base),
         "HTTP_PROXY":"http://127.0.0.1:9","HTTPS_PROXY":"http://127.0.0.1:9","NO_PROXY":"localhost,127.0.0.1",
         "OPENCODE_DISABLE_MODELS_FETCH":"1","OPENCODE_DISABLE_CLAUDE_CODE":"1",
         "OPENCODE_CONFIG_PROJECT_DISABLE":"1","OPENCODE_FILEWATCHER_DISABLE":"1","OPENCODE_DISABLE_FFF":"1",
         "OPENCODE_DISABLE_AUTOUPDATE":"1","OPENCODE_DISABLE_DEFAULT_PLUGINS":"1","OPENCODE_DISABLE_MCP":"1",
         "DO_NOT_TRACK":"1","OTEL_SDK_DISABLED":"true","GIT_CONFIG_NOSYSTEM":"1","GIT_TERMINAL_PROMPT":"0",
         "OPENCODE_PASSWORD":secrets.token_urlsafe(48)}
    for key in ["APPDATA","LOCALAPPDATA","XDG_DATA_HOME","XDG_CACHE_HOME","XDG_STATE_HOME","XDG_CONFIG_HOME","TEMP","BUN_INSTALL_CACHE_DIR"]:
        path=base/key
        path.mkdir()
        env[key]=str(path)
    env["TMP"]=env["TMPDIR"]=env["TEMP"]
    config=base/"XDG_CONFIG_HOME/opencode"
    config.mkdir()
    env["OPENCODE_CONFIG_DIR"]=str(config)
    (config/"opencode.json").write_text(json.dumps({"update":"disable","share":"disabled","mcp":{}}))
    work=base/"work"
    work.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    proc=subprocess.Popen([exe,"serve","--hostname","127.0.0.1","--port",str(port)],env=env,cwd=work,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        check_port=("$ErrorActionPreference='Stop'; $l=@(Get-NetTCPConnection -State Listen -OwningProcess "+
                    str(proc.pid)+" -ErrorAction SilentlyContinue); if($l.Count -ne 1 -or $l[0].LocalAddress -ne '127.0.0.1' -or $l[0].LocalPort -ne "+str(port)+"){exit 1}")
        for _ in range(80):
            require(proc.poll() is None,"child exited before handshake")
            with socket.socket() as sock:
                sock.settimeout(.15)
                if sock.connect_ex(("127.0.0.1",port))==0:
                    break
            time.sleep(.1)
        require(subprocess.run([shell,"-NoProfile","-NonInteractive","-Command",check_port],env=ps_env,capture_output=True,timeout=20).returncode==0,"unexpected socket owner or bind")
        unauth=http.client.HTTPConnection("127.0.0.1",port,timeout=4)
        unauth.request("GET","/api/info")
        status=unauth.getresponse().status
        unauth.close()
        require(status in (401,403),"unauthenticated info not refused")
        api=OpenCode(port,env["OPENCODE_PASSWORD"],proc.pid,str(work),timeout=8)
        api.handshake()
        info=api.call("GET","/info")
        require(Path(info["paths"]["tmp"]).resolve().is_relative_to(base.resolve()),"tmp outside synthetic root")
        require(isinstance(info["urls"],list),"unexpected schema")
        print("Loopback, owner PID, unauthorized",status,"Basic /api/info, version",VERSION,"and isolated tmp OK",flush=True)
        sessions=api.sessions()
        require(sessions["data"]==[] and isinstance(sessions["cursor"],dict),"unexpected synthetic sessions")
        print("GET /api/session synthetic empty result and cursor OK",flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=8)
        print("Owned engine exited",flush=True)

with tempfile.TemporaryDirectory(dir=guard(ROOT/"tests"),prefix="session-real-") as tmp:
    probe(Path(tmp))

