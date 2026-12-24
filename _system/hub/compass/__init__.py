"""Route-only projection. No WebChannel slots or web-callable operations."""
import json, time
from PySide6.QtCore import QObject, QTimer, QEvent
from PySide6.QtWebEngineCore import QWebEngineScript

_GEOMETRY = """(()=>{const el=document.querySelector("main > [data-compass-pane]"),d=document.documentElement;
 if(!el||document.querySelector(".overlay,dialog[open],.menu,.pop,.hub-guide"))return "";
 const b=el.getBoundingClientRect();return JSON.stringify([el.dataset.compassPane,d.lang,d.dataset.theme,
 [b.x,b.y,b.width,b.height,innerWidth,innerHeight],matchMedia("(prefers-reduced-motion: reduce)").matches]);
})()"""

class Portal(QObject):
    """Web view can select a page but cannot issue actions inside it."""
    def __init__(self,window,host):
        super().__init__(window)
        self.window=window;self.host=host;self.page=host.page
        self.panel=None;self.kind='';self.generation=0;self.pending=False;self.closed=False
        self.tick=QTimer(self);self.tick.setInterval(180);self.tick.timeout.connect(self.position)
        self.page.urlChanged.connect(self.route)
        self.page.loadStarted.connect(self.leave)
        self.page.loadFinished.connect(self.route)
        window.installEventFilter(self)
    def eventFilter(self,obj,e):
        if not self.closed and self.kind:
            if e.type() in (QEvent.Resize,QEvent.Show):self.position()
            if e.type()==QEvent.Hide and self.panel:self.panel.suspend()
        return False
    def current(self):
        url=self.page.url()
        if self.closed or not self.host._local(url):return ''
        route=url.fragment()
        if route in ('/control','/memory'):return route[1:]
        if route in ('/sky','/sky/'):return 'control'
        return {('/sky/'+k):k for k in ('control','memory','browser','options')}.get(route,'')
    def leave(self,*args):
        self.tick.stop();self.generation+=1;self.pending=False;self.kind=''
        if self.panel:
            from route_motion import reset_route
            reset_route(self.panel)
            self.panel.suspend();self.panel.hide()
    def route(self,*args):
        if self.closed:return
        origin=self.current()
        if origin!=self.kind:self.leave()
        self.kind=origin
        if origin:
            self.tick.start()
            self.position()
    def position(self):
        if self.closed or self.pending or not self.kind or not self.window.isVisible():return
        generation=self.generation;self.pending=True
        def ready(raw):
            if self.closed or generation!=self.generation:return
            self.pending=False
            try:
                if not raw or len(raw)>400 or self.current()!=self.kind:
                    if self.panel and not self.panel.isHidden():self.panel.suspend();self.panel.hide()
                    return
                kind,lang,theme,rect,reduced=json.loads(raw)
                bounds=self.host._rect(rect)
                if kind!=self.kind or bounds.isEmpty():
                    if self.panel and not self.panel.isHidden():self.panel.suspend();self.panel.hide()
                    return
                if self.panel is None:
                    from .studio import Studio
                    self.panel=Studio(self.window,self.window.hub.paths.data,self.window.hub.profile)
                self.panel.present(kind,lang=='en',theme in ('dark','graphite'),
                                   reduced is True or getattr(self.window,'_motion',True) is False)
                if self.panel.geometry()!=bounds:self.panel.setGeometry(bounds)
                if self.panel.isHidden():
                    self.panel.show();self.panel.raise_()
                from route_motion import reveal_route,route_groups
                reveal_route(self.panel,kind,lambda:route_groups(self.panel.stack.currentWidget().widget()),reduced is True)
            except Exception as exc:
                self.leave()
                self.window.hub.log.add("warning","Compass: "+type(exc).__name__,"warn")
        self.page.runJavaScript(_GEOMETRY, QWebEngineScript.ScriptWorldId.ApplicationWorld.value,ready)
    def dispose(self):
        self.closed=True;self.leave()
        self.window.removeEventFilter(self)
        if self.panel:self.panel.deleteLater();self.panel=None
