"""Actual native Hub smoke in a fresh test-owned source copy.
No active Hub, original profile, real sensor, provider or CLI. Existing Python
3.14.4/Qt runtime is not the pinned packaged distribution.
"""
from pathlib import Path
import os, sys, stat, json, time, re, shutil, socket, subprocess, tempfile

STAGE=Path(__file__).resolve().parents[2]
assert STAGE.name=="work" and STAGE.parent.name=="7.5.0"
ART=STAGE/"tests"/"artifacts"
IDS=("hub.temperatures","hub.mistralember","hub.telegram","hub.skyline","hub.model-similarity")
ROUTES={
 "hub.temperatures": ("/desktop/thermal","/desktop/thermal/settings"),
 "hub.mistralember": tuple("/mistralember/"+n for n in ("home","models","prompts","activity","settings")),
 "hub.telegram": tuple("/telegram/"+n for n in ("overview","moderation","settings")),
 "hub.skyline": tuple("/sky/"+n for n in ("control","browser","memory","options")),
 "hub.model-similarity": ("/models/dubias",),
}
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));return sock.getsockname()[1]
def copy_program(dest):
    # Read only explicit staged source program trees, not any data/config/cache/keys.
    dest.mkdir()
    shutil.copyfile(STAGE/"app.pyw",dest/"app.pyw")
    for area,types in (
        ("_system/hub",{".py",".ico",".ttf",".woff2",".txt"}),
        ("_system/ui",{".js",".css",".html",".svg",".png",".ico",".woff2",".woff",".ttf"}),
        ("_system/shell",{".exe",".dll"}),
    ):
        base=STAGE/area
        for f in base.rglob("*"):
            if not f.is_file() or f.is_symlink() or not f.resolve().is_relative_to(base.resolve()):
                continue
            if f.suffix not in types: continue
            if f.suffix==".txt" and f.name not in ("requirements.txt","Inter-LICENSE.txt","JetBrainsMono-OFL.txt","OFL.txt","LICENSE.txt"):
                continue
            target=dest/f.relative_to(STAGE)
            target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,target)
    for mid in IDS:
        rel=Path("_system/modules/builtin")/mid/"module.json"
        source=STAGE/rel; assert source.is_file() and not source.is_symlink()
        target=dest/rel; target.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(source,target)
    (dest/"Modules"/"local").mkdir(parents=True)
    assert not (dest/"_system"/"data").exists()
    assert all(p.exists() for p in (dest/"_system"/"hub"/"hub_modules.py",dest/"_system"/"ui"/"index.html"))
def audit_install(certified_home):
    blocked=[]
    real_home=Path(os.environ["HUB_QA_REAL_HOME"]).resolve()
    fixture=certified_home.parent
    runtime=Path(sys.base_prefix).resolve()
    def check(event,args):
        if event in {"subprocess.Popen","os.system","os.spawn","os.exec","os.startfile","hub.sensors.interactive_uac"}:
            blocked.append(event);raise PermissionError("QA denies external launch")
        if event in {"socket.connect","socket.bind","socket.getaddrinfo","socket.sendto"}:
            a=args[0] if event=="socket.getaddrinfo" else args[1]
            if isinstance(a,tuple):a=a[0]
            if a not in ("127.0.0.1","::1","localhost",None):
                blocked.append(event);raise PermissionError("QA denies non-loopback sockets")
        if event=="open" and args and isinstance(args[0],(str,bytes,os.PathLike)):
            try:
                p=Path(os.fsdecode(args[0])).resolve()
            except (ValueError,OSError):return
            if p.is_relative_to(real_home) and not (p.is_relative_to(fixture) or p.is_relative_to(runtime) or p==Path(__file__).resolve()):
                blocked.append("personal-file");raise PermissionError("QA denies real user file reads")
    sys.addaudithook(check)
    return blocked
def child(phase):
    root=Path.cwd().resolve()
    assert root.name=="app" and root.parent.name.startswith("native-modules-")
    assert root.parent.is_relative_to(ART.resolve())
    home=Path.home().resolve();assert home==root.parent/"profile"
    blocked=audit_install(home)
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec,spec_from_loader
    entry=str(root/"app.pyw")
    sys.argv=[entry,"--smoke-test","--no-tunnel","--profile","moduleqa","--port",os.environ["HUB_QA_PORT"]]
    loader=SourceFileLoader("native_rebuilt_qa",entry)
    module=module_from_spec(spec_from_loader(loader.name,loader));loader.exec_module(module)
    from PySide6.QtCore import QTimer,QEventLoop
    from PySide6.QtWebEngineCore import QWebEngineUrlRequestInterceptor
    checks=[]
    def inspect(app,win):
        assert app.platformName()=="offscreen" and win._smoke
        page=win.view.page()
        class NoExternal(QWebEngineUrlRequestInterceptor):
            attempts=0
            def interceptRequest(self,info):
                u=info.requestUrl()
                if u.scheme() in ("http","https","ws","wss") and u.host() not in ("127.0.0.1","localhost"):
                    self.attempts+=1;info.block(True)
        guard=NoExternal(page);page.profile().setUrlRequestInterceptor(guard)
        win.resize(1340,840);win.show()
        def wait(ms=30):
            loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
        def ready(fn,label,seconds=12):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                if fn():return
                wait()
            raise AssertionError("Timeout: "+label)
        def js(expression):
            out=[];page.runJavaScript(expression,out.append)
            ready(lambda:bool(out),"JavaScript result")
            return out[0]
        def selector(s):return bool(js("!!document.querySelector("+json.dumps(s)+")"))
        def click(s):
            ready(lambda:selector(s),s)
            js("document.querySelector("+json.dumps(s)+").click()")
        def nav(route):
            js("location.hash="+json.dumps(route));wait(100)
        def check(value,label):
            if not value:raise AssertionError(label)
            checks.append(label)
        def snapshot():
            # Native registry route response is read through the real UI fetch.
            # Poll only page projection; never expose the local key.
            n=js("document.querySelectorAll('.modules-card').length")
            return n==5
        def state(mid):
            return win._module_enabled(mid)
        def check_core():
            nav("/");ready(lambda:selector(".home-composer textarea"),"Home")
            js("document.querySelector('.home-composer textarea').value='unsent fixture';document.querySelector('.home-composer textarea').dispatchEvent(new Event('input',{bubbles:true}))")
            nav("/models");ready(lambda:selector(".prov-grid"),"Models")
            nav("/rooms");ready(lambda:selector(".rooms-page"),"Rooms")
            nav("/settings");ready(lambda:selector(".set-card"),"Settings")
            nav("/");ready(lambda:selector(".home-composer textarea"),"Home")
            check(js("document.querySelector('.home-composer textarea').value")== "unsent fixture","unsent core draft preserved")
        def check_native_routes():
            check(win._ember is not None,"shared Ember host present")
            check(win._compass is not None and win._telegram is not None and win._desktop_tabs is not None,"all enabled native portal adapters created")
            check(not win._desktop_tabs.live,"thermal fixture cannot read live sensors")
            for route in ROUTES["hub.mistralember"]:
                name=route.rsplit("/",1)[1];nav(route)
                ready(lambda:win._ember.panel is not None and win._ember.panel.current_page()==name and win._ember.frame.isVisible(),"Ember "+name)
                check(win._ember.panel._pages[name].horizontalScrollBar().maximum()==0,"Ember "+name+" native visible")
            from ember import engine
            check(engine.gateway_state()["status"]=="isolated","Ember gateway isolated")
            for route in ROUTES["hub.telegram"]:
                name=route.rsplit("/",1)[1];nav(route)
                ready(lambda:win._telegram.panel is not None and win._telegram.panel.isVisible() and win._telegram.kind==name,"Telegram "+name)
                check(selector('[data-telegram-pane="'+name+'"][data-native-state="ready"]'),"Telegram "+name+" native ready")
            for route in ROUTES["hub.skyline"]:
                name=route.rsplit("/",1)[1];nav(route)
                ready(lambda:win._compass.panel is not None and win._compass.panel.isVisible() and win._compass.kind==name,"Skyline "+name)
                check(selector('[data-compass-pane="'+name+'"]'),"Skyline "+name+" native visible")
            nav("/desktop/thermal")
            ready(lambda:win._desktop_tabs.frames.get("thermal") is not None and win._desktop_tabs.frames["thermal"].isVisible(),"thermal native visible")
            check(win._desktop_tabs.monitor is not None and not win._desktop_tabs.live,"thermal native reads isolated")
            nav("/desktop/thermal/settings");ready(lambda:selector("[data-thermal-settings]"),"thermal settings")
            check(selector("[data-thermal-settings]"),"thermal settings retained")
            nav("/models/dubias");ready(lambda:selector("#dubias-native"),"model similarity")
            check(selector("#dubias-native"),"model similarity original view")
        def blocked_routes(mid):
            for route in ROUTES[mid]:
               nav(route);wait(450)
               if mid=="hub.temperatures":s="[data-desktop-pane],[data-thermal-settings]"
               elif mid=="hub.mistralember":s="[data-ember-panel]"
               elif mid=="hub.telegram":s="[data-telegram-pane]"
               elif mid=="hub.skyline":s="[data-compass-pane]"
               else:s="#dubias-native"
               check(not selector(s),"disabled route stays closed "+route)
        def run():
            try:
                ready(lambda:selector(".home-composer textarea") and not selector(".hub-guide"),"Home real renderer")
                check_core()
                nav("/modules");ready(snapshot,"five builtin registry cards")
                if phase=="default-disable":
                    check(all(state(m) for m in IDS),"all five enabled default")
                    check_native_routes()
                    for mid in IDS:
                        nav("/modules");ready(snapshot,"Module page")
                        click('[data-module-id="'+mid+'"] [data-module-action="disable"]')
                        ready(lambda:not state(mid),mid+" real disable")
                        ready(lambda:selector('[data-module-id="'+mid+'"] [data-module-action="enable"]'),mid+" UI updated")
                        blocked_routes(mid)
                    check(not any(state(m) for m in IDS),"all five disabled")
                    check_core()
                elif phase=="disabled-enable":
                    check(not any(state(m) for m in IDS),"disabled profile restored across process")
                    check(win._ember is not None and not win._ember._configured,"shared host has no Ember feature startup")
                    check(win._telegram is None and win._compass is None and win._desktop_tabs is None,"disabled native adapters not instantiated")
                    for mid in IDS:
                        blocked_routes(mid)
                        nav("/modules");ready(snapshot,"Module page")
                        click('[data-module-id="'+mid+'"] [data-module-action="enable"]')
                        ready(lambda:selector('[data-module-id="'+mid+'"] [data-module-action="disable"]'),mid+" UI desired enabled")
                        check(state(mid)==(mid=="hub.model-similarity"),mid+" restart gate")
                    check(selector(".modules-page [role=status]"),"restart requirement visible")
                else:
                    check(all(state(m) for m in IDS),"re-enabled after actual restart")
                    check_native_routes()
                check(guard.attempts==0,"no external renderer requests")
                print("PASS",phase,len(checks),"native/default state/route checks",flush=True)
                app.exit(0)
            except Exception as exc:
                print("FAIL",phase,repr(exc),"completed",checks,"registry",bool(win.hub.module_registry),"rows",js("document.querySelectorAll('.modules-card').length"),flush=True)
                app.exit(5)
        QTimer.singleShot(150,run)
        QTimer.singleShot(65000,lambda:app.exit(6))
    module.smoke_check=inspect
    code=module.main()
    assert not blocked, ("QA denied unexpected operations",blocked)
    return code
def run():
    ART.mkdir(parents=True,exist_ok=True);assert ART.resolve()==ART
    with tempfile.TemporaryDirectory(prefix="native-modules-",dir=ART,ignore_cleanup_errors=True) as tmp:
        base=Path(tmp).resolve();dest=base/"app";copy_program(dest)
        home=base/"profile";appdata=home/"AppData"/"Roaming";local=home/"AppData"/"Local";temp=base/"tmp"
        for p in (appdata,local,temp,home/"Desktop"):p.mkdir(parents=True,exist_ok=True)
        env={**os.environ,"HUB_QA_REAL_HOME":str(Path.home()),"HOME":str(home),"USERPROFILE":str(home),
             "HOMEDRIVE":home.drive,"HOMEPATH":str(home)[len(home.drive):],"APPDATA":str(appdata),"LOCALAPPDATA":str(local),
             "TEMP":str(temp),"TMP":str(temp),"TMPDIR":str(temp),"QT_QPA_PLATFORM":"offscreen","QT_SCALE_FACTOR":"1",
             "QTWEBENGINE_CHROMIUM_FLAGS":"--disable-gpu --disable-background-networking --disable-component-update --disable-sync",
             "PYTHONDONTWRITEBYTECODE":"1"}
        for phase in ("default-disable","disabled-enable","restored"):
            port=free_port();env["HUB_QA_PORT"]=str(port)
            result=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).resolve()),phase],cwd=dest,env=env,timeout=85,
                                   stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf8",errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            print(result.stdout,end="",flush=True)
            if result.returncode:
                # Do not print any ephemeral query/auth value from Qt.
                print(re.sub(r"([?&]k=)[^&#\s]+",r"\1[redacted]",result.stderr)[-2400:],file=sys.stderr)
                return result.returncode
            with socket.socket() as check:
                check.settimeout(.5);assert check.connect_ex(("127.0.0.1",port))!=0,"Test listener still open"
        print("PASS three separate native Qt processes; per-profile module state persisted; local listeners closed")
    return 0
if __name__=="__main__":
    raise SystemExit(child(sys.argv[1]) if len(sys.argv)==2 else run())
