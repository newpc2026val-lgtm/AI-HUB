"""Private native overlay. JavaScript reports only the selected route and geometry."""
import json
from PySide6.QtWebEngineCore import QWebEngineScript
from compass import Portal as Base
GEOMETRY="""(()=>{const e=document.querySelector("main > [data-telegram-pane]"),d=document.documentElement;
if(!e)return "";
if(Array.from(document.querySelectorAll(".overlay,dialog[open],.menu,.pop,.hub-guide")).some(n=>
 n.getClientRects().length&&getComputedStyle(n).visibility!=="hidden"))return JSON.stringify(["covered",e.dataset.telegramPane]);
if(e.dataset.nativeState==="error")return "";
const b=e.getBoundingClientRect();return JSON.stringify([e.dataset.telegramPane,d.lang,d.dataset.theme,
[b.x,b.y,b.width,b.height,innerWidth,innerHeight],matchMedia("(prefers-reduced-motion: reduce)").matches,d.dataset.accent||"blue",matchMedia("(forced-colors: active)").matches]);})()"""
class Portal(Base):
    def current(self):
        url=self.page.url()
        if self.closed or not self.host._local(url):return ""
        route=url.fragment()
        if route in ("/telegram","/telegram/"):return "overview"
        return {"/telegram/"+k:k for k in ("overview","moderation","rules","lab","journal","settings")}.get(route,"")
    def open_settings(self):
        if not self.closed and self.kind==self.current()=="overview":
            self.host._evaluate("location.hash='#/telegram/settings'")

    def position(self):
        if self.closed or self.pending or not self.kind or not self.window.isVisible():return
        if self.panel and self.panel.isVisible() and self.panel.state and self.panel.state[0]!=self.kind:self.panel.hide()
        gen=self.generation;self.pending=True
        def ready(raw):
            if self.closed or gen!=self.generation:return
            self.pending=False
            try:
                if not raw or len(raw)>400 or self.current()!=self.kind:
                    if self.panel:self.panel.hide()
                    return
                state=json.loads(raw)
                if state==["covered",self.kind]:
                    if self.panel:self.panel.hide()
                    self.host.publish_pane("telegram",self.kind,"covered")
                    return
                k,lang,theme,rect,reduced,*appearance=state;bounds=self.host._rect(rect)
                if k!=self.kind or bounds.isEmpty():
                    if self.panel:self.panel.hide()
                    return
                if not self.panel:
                    from .production import Panel
                    self.panel=Panel(self.window,self.window.hub.paths.data)
                    action=getattr(self.panel,"openSettings",None)
                    if action is not None:action.connect(self.open_settings)
                self.panel.present(k,lang=="en",theme,reduced,*appearance)
                if self.panel.geometry()!=bounds:self.panel.setGeometry(bounds)
                if not self.panel.isVisible():self.panel.show();self.panel.raise_()
                from route_motion import reveal_route
                reveal_route(self.panel,(k,self.panel.detail),self.panel.route_targets,reduced is True)
                self.host.publish_pane("telegram",k,"ready")
            except Exception as exc:
                if self.panel:self.panel.hide()
                self.host.publish_pane("telegram",self.kind,"error")
                self.window.hub.log.add("warning","Telegram: "+type(exc).__name__,"warn")
        self.page.runJavaScript(GEOMETRY,QWebEngineScript.ScriptWorldId.ApplicationWorld.value,ready)
    def dispose(self):
        if self.panel:self.panel.dispose()
        super().dispose()
