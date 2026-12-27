"""Private first-party CodeBuddy SDK login bridge, no model calls or credential reads.
The vendor's pip-installed SDK is intentionally not distributed inside Hub's public executable.
The parent passes the official installed CLI launcher and a private SDK target.
Only coarse auth states leave this helper over stdout. Never print auth URLs or user info.
"""
from pathlib import Path
import sys,os,hashlib,json,threading,urllib.parse,asyncio,re
SDK_VERSION="0.3.314"
SDK_WHEEL_NAME="codebuddy_agent_sdk-0.3.314-py3-none-win_amd64.whl"
SDK_WHEEL_SIZE=76863437
SDK_WHEEL_SHA="2d7e7371346efa659232d883822bfaeadbd3b5261823db2b962b4c38dc2e1240"
PINS={'codebuddy_agent_sdk/auth.py': 'ca571a86fdf5bb1010053878ad1fd1b1b6df31e5d06b46ded53c70d141f3b4df', 'codebuddy_agent_sdk/client.py': '83c1f2086d65279f9c636193bfd7059775d033bd08fb89d84c64a92370aa83d7', 'codebuddy_agent_sdk/py.typed': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'codebuddy_agent_sdk/query.py': '6dd1dc5aff324c47ac21904d81cc630228a769a09e042b235e0fbf708dd52505', 'codebuddy_agent_sdk/types.py': 'ff637d17a39106f904137772897af3033915ef9abf03c64b57eb856341ad384f', 'codebuddy_agent_sdk/_binary.py': 'dc99afe378c1b221f7b103db31198c99980103c05036d9471a7b0bfbbce4d6ae', 'codebuddy_agent_sdk/_errors.py': 'd8b046b7aa6df3bc03cf7218cee73f5c187919af660c01b4a2cd81f1e1a985a6', 'codebuddy_agent_sdk/_message_parser.py': '0b05db3842b946283e58d4a92f4befe4bf5baa28fd34755ab4afa78e9fcbe210', 'codebuddy_agent_sdk/_protocol.py': '91d00182ebb1bcd58ccc80bd4aec465a6d4cd78f4cb77140ecf3ada580e9b76f', 'codebuddy_agent_sdk/_version.py': '16082a2e9facb9e7d576e09f0ea301836d7adf450c2ce261459b6d857760474b', 'codebuddy_agent_sdk/__init__.py': '74389cd63c20dce5ac734c378a57dceda6e02e61dd5f16435bf530918f8679a6', 'codebuddy_agent_sdk/bin/codebuddy-headless.exe': '93ae5e71ee64bffb982a417b26e61916ff6a3ae4ee23fccc8c342c92bd8f3372', 'codebuddy_agent_sdk/mcp/create_sdk_mcp_server.py': '9e4a2f31a30665b326e73fb72ac3beb4fc78d894f44e37ab01833be96ce8ea68', 'codebuddy_agent_sdk/mcp/sdk_control_server_transport.py': '0881b78798142ee6c67103c73d577e186f5c2ecc305437e00e52db6ba64f41bb', 'codebuddy_agent_sdk/mcp/types.py': '0f9764cb0e7c58e23228991cbb4e1bfe37a3c69d69f70a1e09bc832312a9ffe2', 'codebuddy_agent_sdk/mcp/__init__.py': '5a50db1b62c7a4eba5eb7bee33ca77cb74d3bc8142cb5eb1ca22867d449a1777', 'codebuddy_agent_sdk/transport/base.py': '5bf9f9d37ff7ebf5d29d3138ccdc65b485ea6abe21efbc0b87be505ae6890a69', 'codebuddy_agent_sdk/transport/subprocess.py': 'b4227c21e969759c6ed143eb02b65c5cf1e16674f70c479f7be2f66f3ca14b4f', 'codebuddy_agent_sdk/transport/__init__.py': 'cefffc3891e09d68c2227a8e8aedc63856f2e17546bc3c08087a4eb3298e964a', 'codebuddy_agent_sdk/_internal/query.py': 'ff62f663113556fe88ac376a1a4a80d94f07ad1e7b21aacc1bee2498aaf6215f', 'codebuddy_agent_sdk/_internal/__init__.py': 'bbf2d69f0a3902e987734da084ee5e04ad2516e577e7517a930d20d59e3d0136', 'codebuddy_agent_sdk-0.3.314.dist-info/direct_url.json': '282cbfedffb82e85dd150a1decf6f31ed1bf627331d770b87bd4a938fefe28cd', 'codebuddy_agent_sdk-0.3.314.dist-info/INSTALLER': 'ceebae7b8927a3227e5303cf5e0f1f7b34bb542ad7250ac03fbcde36ec2f1508', 'codebuddy_agent_sdk-0.3.314.dist-info/METADATA': '4ba99dd019cd0236635288d7736b045cdae269ab0cc19c1a2616f04637677491', 'codebuddy_agent_sdk-0.3.314.dist-info/RECORD': '2f30e266de99a9ca9ebbde9cb9cb9e134052bb5ce3703613ff4420d19f451583', 'codebuddy_agent_sdk-0.3.314.dist-info/REQUESTED': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'codebuddy_agent_sdk-0.3.314.dist-info/WHEEL': '969a0119a21422276fbdd678a9100feb56c129825db78148dd65c52f9d06cf2a'}
ALLOWED_HOSTS=frozenset(("codebuddy.ai","www.codebuddy.ai","workbuddy.ai","www.workbuddy.ai",
    "copilot.tencent.com","console.tencentcloud.com","intl.cloud.tencent.com","www.tencentcloud.com"))
def official_url(url):
    if not isinstance(url,str) or len(url)>8192 or any(ord(c)<32 or c=="\\" for c in url):return False
    try:
        v=urllib.parse.urlsplit(url)
        return v.scheme=="https" and v.hostname in ALLOWED_HOSTS and v.port in (None,443) and not v.username and not v.password
    except ValueError:return False
def emit(state):
    if state in ("verified","needs_login","waiting","unknown","unavailable","cancelled","signed_out"):
        print(json.dumps({"state":state}),flush=True)
def wheel_shape(path):
    """Only the exact publisher wheel in the separately selected private SDK location."""
    import stat
    try:
        path=Path(path)
        if not path.is_absolute() or ".." in path.parts or path.name!=SDK_WHEEL_NAME:return False
        for part in (*reversed(path.parents),path):
            info=part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&1024:return False
            if part==path:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=SDK_WHEEL_SIZE:return False
            elif not stat.S_ISDIR(info.st_mode):return False
        return True
    except (OSError,ValueError):return False

def profile_name(value):
    # Only documented nonsecret identity labels, printable and bounded. Never infer an email.
    import unicodedata
    if not isinstance(value,str):return ""
    value=value.strip()
    if not 0<len(value)<=96 or value.lower().startswith(("sk-","bearer","http:","https:","eyj")):return ""
    if not all(c.isprintable() and (unicodedata.category(c)[0] in ("L","N","M") or c in " ._-'@+()") for c in value):return ""
    return value

def profile_projection(response):
    try:
        info=response.userinfo
        return {k:v for k in ("user_name","user_nickname") if (v:=profile_name(getattr(info,k,None)))}
    except Exception:return {}

def emit_profile(profile):
    if profile:print(json.dumps({"profile":profile},ensure_ascii=True),flush=True)

def load_sdk(path):
    path=Path(path)
    if path.suffix.lower()==".whl":
        # Direct publisher artifact, never republished or automatically installed. Import
        # only after complete exact-byte verification; explicit CLI path forbids fallback.
        if not wheel_shape(path):return None
        with path.open("rb") as fp:
            if hashlib.file_digest(fp,"sha256").hexdigest()!=SDK_WHEEL_SHA:return None
        if not wheel_shape(path) or "codebuddy_agent_sdk" in sys.modules:return None
        sys.path.insert(0,str(path))
        from codebuddy_agent_sdk import authenticate
        return authenticate
    if not path.is_absolute() or path.resolve()!=path:return None
    # Check every Python source module and installed distribution metadata against the original wheel.
    import stat
    expected=set(PINS)
    expected_dirs={p.as_posix() for n in expected for p in Path(n).parents if p.as_posix()!="."}
    seen=set();dirs_seen=set()
    for here,dirs,files in os.walk(path,followlinks=False):
        folder=Path(here)
        for name in dirs+files:
            item=folder/name
            st=item.stat(follow_symlinks=False)
            if st.st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT:return None
            rel=item.relative_to(path).as_posix()
            if name in dirs:
                if rel not in expected_dirs:return None
                dirs_seen.add(rel)
            else:
                if rel not in expected or st.st_nlink!=1:return None
                with item.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
                if digest!=PINS[rel]:return None
                seen.add(rel)
    if seen!=expected or dirs_seen!=expected_dirs:return None
    sys.path.insert(0,str(path))
    from codebuddy_agent_sdk import authenticate
    return authenticate
async def authenticate_flow(authenticate,launcher,mode,notify=emit,browser=os.startfile,notify_profile=lambda profile:None):
    """One official two-phase login flow. Never opens a URL on status-only checks."""
    flow=None
    import anyio
    try:
        flow=await authenticate(method_id="external",environment="external",codebuddy_code_path=str(launcher),timeout=180)
        url=flow.auth_url
        if url=="":
            response=await flow.wait(timeout=6)
            notify_profile(profile_projection(response))
            notify("verified")
            return
        if not official_url(url):
            notify("unknown")
            return
        if mode=="check":
            notify("needs_login")
            return
        browser(url)               # first-party URL, only after genuine owner-selected login
        notify("waiting")
        response=await flow.wait(timeout=180)
        notify_profile(profile_projection(response))
        notify("verified")
    except Exception:
        notify("unknown")
    finally:
        if flow is not None:
            # The SDK owns its AnyIO task group; close it from the same task without
            # nesting a new cancel scope around its close operation.
            try:await flow.cancel()
            except Exception:pass
def _native_entries(entries,fields):
    # This isolated -I helper only emits sanitized public model IDs/names; never emit the raw SDK response.
    rows=[];seen=set()
    for m in entries[:4096]:
        mid=getattr(m,fields[0],None)
        if not isinstance(mid,str) and isinstance(m,dict):
            mid=m.get(fields[0]) or m.get("modelId") or m.get("id") or m.get("value")
        if not isinstance(mid,str) or len(mid)>160 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,95}(?:[/:][A-Za-z0-9][A-Za-z0-9_.+-]{0,95}){0,2}",mid):continue
        normalized=mid[len("custom-local:"):] if mid.startswith("custom-local:") else mid
        if (".." in mid or not normalized or normalized.lower().startswith(("custom-local:","custom-local/","custom:","custom/","sk-","bearer:","http:","https:","hub-byok--"))
            or (mid!=normalized and any(x in normalized for x in ("custom-local:","://"))) or mid in seen):continue
        name=getattr(m,fields[1],None)
        if name is None and isinstance(m,dict):name=m.get(fields[1]) or m.get("displayName") or m.get("name")
        if not isinstance(name,str) or not 0<len(name.strip())<=120 or not all(c.isprintable() for c in name):name=mid
        rows.append({"id":mid,"name":name.strip()});seen.add(mid)
    return rows

async def catalog_flow(client_type,options_type,launcher):
    opts=options_type(codebuddy_code_path=str(launcher),cwd=os.getcwd(),tools=[],mcp_servers={},
        persist_session=False,setting_sources=[],permission_mode="default",max_turns=1,
        extra_args={"strict-mcp-config":None,"settings":'{"disableAllHooks":true}'},stderr=lambda _:None)
    async with client_type(opts) as client:
        # Both are public metadata-only SDK calls, never query(), authenticate(), raw config or history.
        for method,fields in (("get_available_models",("model_id","name")),("supported_models",("value","display_name"))):
            try:
                entries=await getattr(client,method)()
                if not isinstance(entries,list):continue
                rows=_native_entries(entries,fields)
                if rows:return rows
            except Exception:continue
    return []

async def logout_flow(logout,launcher,notify=emit):
    try:
        await logout(environment="external",codebuddy_code_path=str(launcher))
        notify("signed_out")
    except Exception:notify("unknown")

async def run(sdk,launcher,mode):
    import anyio
    try:authenticate=load_sdk(sdk)
    except Exception:authenticate=None
    if authenticate is None:emit("unavailable");return
    with anyio.CancelScope() as scope:
        loop=asyncio.get_running_loop()
        def control():
            try:
                if os.read(sys.stdin.fileno(),32).strip()==b"cancel":loop.call_soon_threadsafe(scope.cancel)
            except (OSError,RuntimeError):pass
        threading.Thread(target=control,daemon=True).start()
        if mode=="catalog":
            from codebuddy_agent_sdk import CodeBuddySDKClient,CodeBuddyAgentOptions
            entries=await catalog_flow(CodeBuddySDKClient,CodeBuddyAgentOptions,launcher)
            print(json.dumps({"models":entries},ensure_ascii=True),flush=True)
        elif mode=="logout":
            from codebuddy_agent_sdk import logout
            await logout_flow(logout,launcher)
        else:
            await authenticate_flow(authenticate,launcher,mode,notify_profile=emit_profile if Path(sdk).suffix.lower()==".whl" else lambda _:None)
    if scope.cancel_called:emit("cancelled")
if __name__=="__main__":
    # Parent assigns this helper to a kill-on-close process job before permitting it to start.
    if len(sys.argv)!=4 or sys.argv[3] not in ("check","auto","catalog","logout") or sys.stdin.readline().strip()!="go":sys.exit(2)
    try:
        import anyio
        anyio.run(run,*sys.argv[1:])
    except Exception:emit("unknown")
