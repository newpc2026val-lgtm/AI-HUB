"""Read-only bundled React components; not a WebChannel or action bridge."""
import json
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor
from PySide6.QtWebEngineCore import (QWebEnginePage,QWebEngineProfile,QWebEngineSettings,QWebEngineUrlRequestInterceptor)
from PySide6.QtWebEngineWidgets import QWebEngineView
from .providers import Closed

ASSETS=frozenset({"index.html","bundle.js","bundle.css","tailwind.css"})
class Fence(QWebEngineUrlRequestInterceptor):
    def __init__(self,root,parent):
        super().__init__(parent);self.root=root
        self.denials=0
    def interceptRequest(self,info):
        url=info.requestUrl()
        if url.scheme()=="file" and not url.hasQuery() and url.host()=="":
            p=Path(url.toLocalFile())
            if p.parent==self.root and p.name in ASSETS:
                return
        self.denials+=1;info.block(True)

class ReadOnlyPage(QWebEnginePage):
    def __init__(self,profile,parent):
        super().__init__(profile,parent);self.entry=QUrl()
    def createWindow(self,_):return None
    def acceptNavigationRequest(self,url,typ,main):
        return bool(main and url==self.entry)

def step_bits(state):
    if not isinstance(state,(tuple,list)) or len(state)!=3 or any(type(x) is not bool for x in state):
        raise Closed("setup")
    return "".join("1" if v else "0" for v in state)

class ComponentView(QWebEngineView):
    def __init__(self,parent,kind,state,en,theme,reduced):
        super().__init__(parent)
        if kind not in ("setup","demo"):raise Closed("setup")
        self.bits=step_bits(state) if kind=="setup" else "000";self.kind=kind
        root=Path(__file__).absolute().parent/"components"
        if root.resolve()!=root or not root.is_dir() or any(
            (root/name).resolve()!=(root/name) or not (root/name).is_file() for name in ASSETS):
            raise Closed("setup")
        self.setObjectName("tgVerifiedComponent")
        self.setAccessibleName(("Setup progress" if kind=="setup" else "Local example") if en
                               else ("Стан підключення" if kind=="setup" else "Локальний приклад"))
        self.setMinimumHeight(184 if kind=="setup" else 180)
        self.profile=QWebEngineProfile()
        self.fence=Fence(root,self.profile);self.profile.setUrlRequestInterceptor(self.fence)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.NoPersistentCookies)
        self.profile.setHttpCacheType(QWebEngineProfile.NoCache)
        self.profile.downloadRequested.connect(lambda req:req.cancel())
        p=ReadOnlyPage(self.profile,self);p.destroyed.connect(self.profile.deleteLater)
        self.setPage(p)
        s=p.settings();s.setUnknownUrlSchemePolicy(QWebEngineSettings.DisallowUnknownUrlSchemes)
        for name in ("LocalContentCanAccessRemoteUrls","JavascriptCanAccessClipboard","JavascriptCanPaste",
                     "JavascriptCanOpenWindows","PluginsEnabled","WebGLEnabled","PdfViewerEnabled","ScreenCaptureEnabled",
                     "AllowRunningInsecureContent","AutoLoadIconsForPage"):
            a=getattr(QWebEngineSettings.WebAttribute,name,None)
            if a is not None:s.setAttribute(a,False)
        p.featurePermissionRequested.connect(lambda url,feat:p.setFeaturePermission(url,feat,QWebEnginePage.PermissionDeniedByUser))
        dark=theme in ("dark","graphite",True)
        p.setBackgroundColor(QColor("#222327" if dark else "#ffffff"))
        fragment=f'{kind}.{"en" if en else "uk"}.{"dark" if dark else "light"}.{self.bits}.{int(reduced is True)}'
        url=QUrl.fromLocalFile(str(root/"index.html"));url.setFragment(fragment)
        p.entry=url
        self.loadFinished.connect(self._refresh_after_load)
        self.setUrl(url)
    def set_steps(self,state):
        if self.kind!="setup":return
        bits=step_bits(state)
        if bits!=self.bits:
            self.bits=bits;self._refresh_after_load(True)
    def _refresh_after_load(self,ok):
        if ok and self.kind=="setup":
            self.page().runJavaScript("window.updateSetupProgress?.("+json.dumps(self.bits)+")")
