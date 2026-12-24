"""Local-only, presentation-only bridge from Rebuilt's router to one Ember QWidget.

No C++ methods to read files, send requests, handle credentials or run commands
are exposed. The channel lives in the single main frame's isolated script world.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QFile, QIODevice, QObject, QPoint, QRect, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QIcon, QShortcut
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineScript
from PySide6.QtWidgets import QApplication, QLayout, QVBoxLayout, QWidget

_TABS = ("home", "models", "prompts", "activity", "settings")
_BASE = "/mistralember/"
_WORLD = QWebEngineScript.ScriptWorldId.ApplicationWorld.value

# Observe layout changes instead of polling Chromium. Do not observe typing,
# values, text nodes or user data. Native input is never reflected into the DOM.
_WATCH = r"""
new QWebChannel(qt.webChannelTransport, channel => {
 const relay=channel.objects.ember;
 if(channel.objects.desktop) window.hubDesktopLayout?.(channel.objects.desktop);
 const doc=document.documentElement;
 const reduced=matchMedia("(prefers-reduced-motion: reduce)");
 const modal=".overlay,dialog[open],.menu,.pop,.hub-guide";
 const overlays=()=>Array.from(document.querySelectorAll(modal)).some(el=>
   el.getClientRects().length && getComputedStyle(el).visibility!=="hidden");
 let slot=null, queued=false, previous="";
 const resize=new ResizeObserver(schedule);
 function schedule() {
   if (!queued) { queued=true; requestAnimationFrame(sync); }
 }
 function sync() {
   queued=false;
   const current=(location.hash==="#/mistralember"||location.hash.startsWith("#/mistralember/")) ?
       document.querySelector("main > [data-ember-panel]") : null;
   if(slot!==current){
     resize.disconnect();slot=current;
     if(slot) resize.observe(slot);
   }
   const box=slot?.getBoundingClientRect();
   const obscured=!!slot && overlays();
   const data=JSON.stringify({
     pane:slot?.dataset.emberPanel||"", lang:slot?.dataset.emberLang||doc.lang,
     theme:doc.dataset.theme, reduced:reduced.matches, covered:obscured,
     rect:box?[box.x,box.y,box.width,box.height,innerWidth,innerHeight]:[]
   });
   if(previous!==data) relay.layout(data);
   previous=data;
 }
 const observer=new MutationObserver(() => {
   if(slot || (location.hash==="#/mistralember"||location.hash.startsWith("#/mistralember/"))) schedule();
 });
 observer.observe(doc,{subtree:true,childList:true,attributes:true,
   attributeFilter:["data-ember-panel","data-ember-lang","lang","data-theme","open","hidden"]});
 new MutationObserver(schedule).observe(doc,{attributes:true,attributeFilter:["lang","data-theme"]});
 addEventListener("ember-refresh-layout", () => {previous=""; schedule();});
 document.addEventListener("hub-native-pane-retry",ev=>{
   if (ev.target===slot) { previous=""; schedule(); }
 });
 addEventListener("scroll",schedule,true);
 addEventListener("hashchange",schedule);addEventListener("resize",schedule);
 addEventListener("pageshow",schedule);reduced.addEventListener("change",schedule);
 schedule();
});
"""


class _LayoutRelay(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner

    @Slot(str)
    def layout(self, encoded):
        if len(encoded) > 640 or self._owner.closing:
            return
        try:
            self._owner.layout(json.loads(encoded))
        except Exception as exc:
            self._owner.fail(exc)


class _Frame(QWidget):
    def __init__(self, owner):
        super().__init__(owner.window)
        self.owner = owner
        self.setObjectName("EmberFrame")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.box = QVBoxLayout(self)
        self.box.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.setWindowTitle("MistralEmber")
        self.shortcuts = []
        for key in ("K", "N"):
            shortcut = QShortcut("Ctrl+" + key, self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda k=key.lower(): owner.shortcut(k))
            self.shortcuts.append(shortcut)



class Portal(QObject):
    """Own one reusable frame. Reparenting preserves focus, scroll and drafts."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.view = window.view
        self.page = self.view.page()
        self.port = int(window.hub.port)
        self.frame = self.panel = None
        self._configured = False
        self._checked_start = False
        self._primary = not window._smoke and not window.hub.profile and QApplication.platformName().lower()=="windows"
        self._refreshing = False
        self._pulse = QTimer(self)
        self._pulse.setInterval(5 * 60 * 1000)
        self._pulse.timeout.connect(self.background_refresh)
        if self._primary:
            self.page.loadFinished.connect(self._loaded)
        self.closing = self.covered = False
        self.reduced = False
        self.bounds = QRect()
        self._status = self._skin = None
        self._hub_lang = "uk"
        self._hub_theme = "dark"
        self._pending = None
        resource = QFile(":/qtwebchannel/qwebchannel.js")
        if not resource.open(QIODevice.OpenModeFlag.ReadOnly):
            raise RuntimeError("Qt WebChannel resource unavailable")
        channel_js = bytes(resource.readAll()).decode("utf-8")
        resource.close()
        self.channel = QWebChannel(self)
        self.relay = _LayoutRelay(self)
        self.channel.registerObject("ember", self.relay)
        self.page.setWebChannel(self.channel, _WORLD)
        script = QWebEngineScript()
        script.setName("Rebuilt · Ember layout")
        script.setWorldId(_WORLD)
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
        script.setRunsOnSubFrames(False)
        origin = json.dumps("http://127.0.0.1:%d" % self.port)
        script.setSourceCode(
            "(() => { if (location.origin !== " + origin +
            " || location.pathname !== '/ui/' || typeof qt==='undefined') return;\n" +
            channel_js + "\n" + _WATCH + "\n})();")
        self.page.scripts().insert(script)
        self.page.urlChanged.connect(self._route_changed)
        self.page.loadStarted.connect(self._load)

    def _local(self, url):
        return (url.scheme() == "http" and url.host() == "127.0.0.1"
                and url.port() == self.port and url.path() == "/ui/")

    def _pane(self, url):
        if self._local(url):
            key = url.fragment().removeprefix(_BASE)
            if key in _TABS and url.fragment() == _BASE + key:
                return key
            if url.fragment() in ("/mistralember","/mistralember/"):
                return "home"
        return None

    def _load(self):
        from route_motion import reset_route
        reset_route(self.panel)
        self._status = None
        self._pending = None
        self.bounds = QRect()
        self._hide_embedded()

    def _hide_embedded(self):
        if self.frame:
            self.frame.hide()

    def _route_changed(self, url):
        if self.closing:
            return
        if self._pane(url) is None:
            from route_motion import reset_route
            reset_route(self.panel)
            self._pending = None
            self.bounds = QRect()
            self._hide_embedded()
        else:
            # The renderer's hashchange can predate browser-side urlChanged.
            # Reconcile only after the address has committed in the host.
            self._pending = None
            self._evaluate("window.dispatchEvent(new Event('ember-refresh-layout'))")

    def _evaluate(self, command):
        if not self.closing and self._local(self.page.url()):
            self.page.runJavaScript(command, _WORLD)

    def publish_pane(self, module, pane, status):
        """Publish only local display state, scoped to the committed pane."""
        spec={"ember": ("mistralember", "emberPanel"), "telegram": ("telegram", "telegramPane")}.get(module)
        if not spec or status not in {"ready","covered","error"} or not pane.isascii() or not pane.isalpha():
            return
        section,attr=spec
        self._evaluate("""(([seg,attr,pane,state])=>{
          if(!location.hash.startsWith('#/'))return;
          const parts=location.hash.slice(2).split("/");
          const expected=parts[1] || (seg==="telegram"?"overview":"home");
          if(parts[0]!==seg||expected!==pane||parts.length>2)return;
          const slot=Array.from(document.querySelectorAll("main > section")).find(n=>n.dataset[attr]===pane);
          if(slot&&slot.dataset.nativeState!==state)slot.dataset.nativeState=state;
        })(""" + json.dumps([section,attr,pane,status]) + ")")

    def _set_status(self, status):
        self._status=status
        pane=self._pane(self.page.url())
        if pane:
            self.publish_pane("ember",pane,{"docked":"ready"}.get(status,status))


    def fail(self, exc):
        self._hide_embedded()
        self._set_status("error")
        if self.window._smoke:
            print("Ember integration error:", type(exc).__name__, flush=True)
        else:
            self.window.hub.log.add("warning", "MistralEmber: " + type(exc).__name__, "warn")

    def _rect(self, numbers):
        if (not isinstance(numbers, list) or len(numbers) != 6
                or any(type(v) not in (float, int) or not math.isfinite(v)
                       or abs(v) > 65536 for v in numbers)):
            return QRect()
        x, y, width, height, vw, vh = numbers
        if min(vw, vh, width, height) < 120:
            return QRect()
        sx, sy = self.view.width()/vw, self.view.height()/vh
        area = QRect(round(x*sx), round(y*sy), round(width*sx), round(height*sy))
        area = area.intersected(self.view.rect())
        area.translate(self.view.mapTo(self.window, QPoint(0, 0)))
        return area

    def layout(self, data):
        url = self.page.url()
        if self.closing or not self._local(url) or not isinstance(data, dict):
            return
        lang = data.get("lang")
        if lang in ("uk", "en"):
            self._hub_lang = lang
        self._hub_theme = "dark" if data.get("theme") in ("dark","graphite") else "light"
        self.reduced = data.get("reduced") is True
        key = self._pane(url)
        if key is None or data.get("pane") != key:
            if not key:
                self._hide_embedded()
            return
        if self._pending and key != self._pending:
            return
        self._pending = None
        self.bounds = self._rect(data.get("rect"))
        self.covered = data.get("covered") is True
        if self.bounds.isEmpty() or self.covered:
            self._hide_embedded()
            if self.covered:
                self._set_status("covered")
            return
        self._refresh_skin()
        changed = self.panel.current_page() != key
        if changed:
            self.panel.show_page(key, notify=False)
        self._attach_here()

    def _profile(self):
        profile = str(self.window.hub.profile or "main")
        if not profile or profile in (".", "..") or not all(c.isalnum() or c in "_-." for c in profile):
            raise ValueError("Invalid Rebuilt profile")
        return Path(self.window.hub.paths.data) / "mistralember" / profile

    def _configure(self):
        if self._configured:
            return
        from . import engine
        # Only the designated, local Desktop. Do not follow redirections
        # into OneDrive, network locations or a different user's profile.
        desktop = Path.home()/"Desktop" if self._primary else None
        engine.configure(self._profile(), gateway_desktop=desktop)
        self._configured=True
        if self._primary:
            self._pulse.start()

    def _loaded(self, ok):
        if not ok or self.closing or not self._local(self.page.url()):
            return
        try:
            self.page.loadFinished.disconnect(self._loaded)
        except (RuntimeError,TypeError):
            pass
        # Once per process, after the first Hub page. Opening a route, restoring
        # the window or reloading the renderer must not restart a stopped service.
        QTimer.singleShot(0, self, self._discover)

    def _discover(self):
        """Read local Gateway defaults at Hub start, independently of
        starting a listener or connecting a paid account. No file chooser."""
        if self.closing or not self._primary:
            return
        try:
            self._configure()
        except (OSError, ValueError, TypeError, RuntimeError, RecursionError) as exc:
            self.window.hub.log.add("warning","MistralEmber: "+type(exc).__name__,"warn")
            return
        if not getattr(self.window.hub,"room_public_disabled",False):
            self._start_saved()

    def _start_saved(self):
        if not self._primary or self.closing or self._checked_start:
            return
        self._checked_start = True
        from . import engine, kit
        if (engine.SERVER.get("obj") or self._refreshing or (self.panel and self.panel._busy)):
            return
        try:
            prefs=engine._checked(self._profile() / "config.json")
            if not prefs.is_file() or prefs.stat().st_size>1_048_576:
                return
            if json.loads(prefs.read_text("utf-8-sig")).get("start_with_hub") is not True:
                return
            self._configure()
            if not engine.CFG.get("start_with_hub") or not engine.persistent_key():
                return
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            return
        self._refreshing=True
        engine.state_set(connecting=True)
        expected=engine.CFG["api_key"]
        def done(res, err):
            self._refreshing=False
            engine.state_set(connecting=False)
            if (self.closing or engine.CFG.get("api_key")!=expected
                    or not engine.CFG.get("start_with_hub") or engine.SERVER.get("obj")):
                return
            if err or not res:
                from .i18n import t
                engine.state_set(last_error=t("embed.service"))
            else:
                ok,msg,details=res
                engine.set_verified_details(details,ok,msg)
                if ok:
                    engine.start_server_auto()
            if self.panel and not self.panel._shut:
                self.panel._tick()
        kit.run_async(self,lambda:engine.check_key({"api_key":expected}),done)

    def background_refresh(self):
        if self.closing or not self._primary or self._refreshing or not self._configured:
            return
        from . import engine, kit
        if not engine.SERVER.get("obj") or (self.panel and self.panel._busy):
            return
        self._refreshing=True
        expected=engine.CFG.get("api_key")
        active=engine.SERVER.get("obj")
        def done(res, err):
            self._refreshing=False
            if (self.closing or not res or err or engine.SERVER.get("obj") is not active
                    or expected!=engine.CFG.get("api_key")):
                return
            ok,msg,extra=res
            if ok:
                engine.set_verified_details(extra,ok,msg)
                engine.sync_approved()
            else:
                engine.state_set(last_error=msg)
            if self.panel and not self.panel._shut:
                self.panel._tick()
        kit.run_async(self,lambda:engine.check_key({"api_key":expected}),done)

    def show_home(self):
        if self.closing:
            return
        self.window.bring_to_front()
        self.select("home")

    def _refresh_skin(self):
        from . import engine, kit, i18n
        if self.frame is None:
            self._configure()
            kit.load_fonts()
            self.frame = _Frame(self)
            self.frame.setWindowIcon(QIcon(kit.app_pixmap(96)))
        lang = engine.CFG.get("language")
        theme = engine.CFG.get("theme")
        choice = (lang if lang in ("uk", "en") else self._hub_lang,
                  theme if theme in ("dark", "light") else self._hub_theme)
        # A native async callback belongs to its originating Panel. Replacing it
        # mid-request would lose both its result and its loading state.
        self._skin_pending = False
        if choice == self._skin:
            return
        if self.panel is not None and self.panel._busy:
            self._skin_pending = True
            return
        from .panels import Panel
        engine.RESOLVED.update(lang=i18n.set_language(choice[0]), theme=kit.set_theme(choice[1]))
        old = self.panel
        new = Panel(self, self.frame)
        if old:
            new.restore_from(old)
            old.dispose()
            self.frame.box.removeWidget(old)
            old.hide()
            old.deleteLater()
        self.panel = new
        self._skin = choice
        self.frame.box.addWidget(new)
        new.show()

    def update_appearance(self):
        self._refresh_skin()

    def appearance(self, setting, value):
        from . import engine
        allowed = {"language": ("uk", "en", "auto"), "theme": ("light", "dark", "system")}
        if value not in allowed.get(setting, ()):
            return
        engine.CFG[setting] = value
        engine.save_config(engine.CFG)
        self._refresh_skin()

    def shortcut(self, key):
        if key in ("k", "n"):
            self.view.setFocus()
            self._evaluate("window.dispatchEvent(new KeyboardEvent('keydown',{ctrlKey:true,key:'" + key + "'}))")

    def select(self, key):
        if key not in _TABS or self.closing:
            return
        current = self._pane(self.page.url())
        if current != key:
            self._pending = key
            self._evaluate("location.hash=" + json.dumps("#" + _BASE + key))

    def _attach_here(self):
        if self.covered or self.bounds.isEmpty():
            self._hide_embedded()
            return
        if self.frame.geometry() != self.bounds:
            self.frame.setGeometry(self.bounds)
        if self.frame.isHidden():
            self.frame.show()
            self.frame.raise_()
        from route_motion import reveal_route
        reveal_route(self.panel,self.panel.current_page(),self.panel.route_targets,self.reduced)
        self._set_status("docked")

    def approve_quit(self):
        if self.closing or not self.panel or not self.panel._p_dirty:
            return True
        self.window.bring_to_front()
        approved=self.panel.approve_quit(self.window)
        if not approved:
            self.panel.show_page("prompts")
        return approved

    def dispose(self):
        if self.closing:
            return
        self.closing = True
        self._pulse.stop()
        self.page.setWebChannel(None, _WORLD)
        if self.frame:
            from . import engine
            if self.panel:
                self.panel.dispose()
            self.frame.hide()
            self.frame.deleteLater()
        if self._configured:
            from . import engine
            engine.shutdown()
