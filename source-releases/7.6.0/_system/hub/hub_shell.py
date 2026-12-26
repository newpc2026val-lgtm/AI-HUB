# -*- coding: utf-8 -*-
"""AI Sync Hub Rebuilt — вікно програми.

Увесь інтерфейс — це веб-сторінка `/ui` (HTML/CSS/JS у `_system/ui`), яку віддає сам хаб.
Типово використовуємо вікно Qt WebEngine; також доступні HubShell, трей, системні
сповіщення, звуки, нативний вибір папки та перезапуск.

Лише за явного вибору --browser інтерфейс відкривається
у вікні Edge/Chrome у режимі застосунку (`--app=…`) — виглядає так само, без вкладок і адресного рядка.
"""
import os
import shutil
import subprocess
import threading
import webbrowser

from PySide6.QtCore import QObject, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMenu, QMessageBox, QScrollArea, QSystemTrayIcon, QWidget

import hub_core as core
import window_chrome as chrome

HAS_WEBENGINE = False
HERE = os.path.dirname(os.path.abspath(__file__))


def ui_text(hub, uk, en):
    """Native menus and embedded controls share the same offline language rule."""
    from PySide6.QtCore import QLocale
    from hub_runtime.services.locale_hint import resolve, windows_region
    return en if resolve(hub.config, windows_region(), QLocale.system().name()) == "en" else uk


APP_MARKS={"orbit":"app-icon.png","slate":"icon-slate.png","tide":"icon-tide.png","paper":"icon-paper.png"}

def app_icon(variant="orbit"):
    # Qt uses the same variant as the desktop shortcut; EXE resources stay immutable.
    name=APP_MARKS.get(variant) if isinstance(variant,str) else None
    if name and name!="app-icon.png":
        path=os.path.join(os.path.dirname(HERE),"ui",name)
        if os.path.isfile(path):
            return QIcon(path)
    # Older desktop installs supply their original ICO. Clean public
    # packages ship only the qualified PNG marks, including Orbit.
    legacy=os.path.join(HERE,"icon.ico")
    if os.path.isfile(legacy):
        return QIcon(legacy)
    return QIcon(os.path.join(os.path.dirname(HERE),"ui","app-icon.png"))


class Bridge(QObject):
    """Потокобезпечний міст між API (робочі потоки) і вікном (головний потік Qt)."""
    notify_sig = Signal(str, str)
    tray_sig = Signal(str, str)
    show_window_sig = Signal()
    restart_sig = Signal()
    icon_sig = Signal()
    appearance_sig = Signal()
    modules_changed_sig = Signal()
    module_catalog_auth_sig = Signal(int)
    tunnel_changed = Signal(str, str, str)
    _clip_get_sig = Signal(object)
    _clip_set_sig = Signal(str)
    _pick_sig = Signal(object)

    def __init__(self, hub):
        super().__init__()
        self.hub = hub
        self._clip_get_sig.connect(self._clip_get)
        self._clip_set_sig.connect(self._clip_set)
        self._pick_sig.connect(self._pick)

    # викликається з потоків API
    def notify(self, title, text):
        self.notify_sig.emit(str(title)[:64], str(text)[:220])

    def progress(self, name, written):
        pass

    def transfer_done(self, name, dest, size):
        pass

    def clipboard_get(self):
        box = {"ev": threading.Event(), "text": ""}
        self._clip_get_sig.emit(box)
        box["ev"].wait(3)
        return box["text"]

    def clipboard_set(self, text):
        self._clip_set_sig.emit(str(text))

    def pick_folder(self):
        box = {"ev": threading.Event(), "path": ""}
        self._pick_sig.emit(box)
        box["ev"].wait(600)
        return box["path"]

    def pick_pet_package(self):
        """Native owner-mediated selection; no HTTP-provided path is accepted."""
        box = {"ev": threading.Event(), "path": "", "purpose": "pet"}
        self._pick_sig.emit(box)
        box["ev"].wait(600)
        return box["path"]

    # виконується в головному потоці
    @Slot(object)
    def _clip_get(self, box):
        try:
            box["text"] = QApplication.clipboard().text()
        finally:
            box["ev"].set()

    @Slot(str)
    def _clip_set(self, text):
        QApplication.clipboard().setText(text)

    @Slot(object)
    def _pick(self, box):
        try:
            win = QApplication.activeWindow()
            title = (ui_text(self.hub, "Виберіть папку, що містить hub.pet", "Select the folder containing hub.pet")
                     if box.get("purpose") == "pet" else
                     ui_text(self.hub, "Виберіть папку для агентів", "Select a folder for agents"))
            box["path"] = QFileDialog.getExistingDirectory(win, title, os.path.expanduser("~")) or ""
        finally:
            box["ev"].set()


def _find_browser():
    cands = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env) or ""
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    cands += [shutil.which("msedge") or "", shutil.which("chrome") or "", shutil.which("chromium") or ""]
    return next((c for c in cands if c and os.path.exists(c)), "")


def load_renderer():
    """Initialize WebEngine on Qt's main thread after the first show event."""
    global HAS_WEBENGINE, Page, QWebEngineView, QWebEngineProfile, QWebEngineSettings
    if HAS_WEBENGINE:
        return
    try:
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView
    except ImportError as exc:
        raise RuntimeError("Установіть PySide6 з QtWebEngine або виберіть --native чи --browser.") from exc

    class Page(QWebEnginePage):
        """Зовнішні посилання (https://…) відкриваємо у звичайному браузері, а не всередині програми."""

        def acceptNavigationRequest(self, url, nav_type, is_main):
            if url.path() == "/ui/__language_country__":
                current = self.url()
                owner = self.parent().window() if hasattr(self.parent(), "window") else None
                port = getattr(getattr(owner, "hub", None), "port", None)
                if (is_main and nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
                        and not getattr(owner, "_smoke", True) and port
                        and getattr(owner, "view", None) is self.parent()
                        and current.path() == "/ui/" and current.fragment() in ("/", "/settings")
                        and not url.hasQuery() and not url.hasFragment()
                        and all(u.scheme() == "http" and u.host() == "127.0.0.1"
                                and u.port() == port and not u.userInfo() for u in (current, url))):
                    from hub_locale_ui import select_once
                    QTimer.singleShot(0, lambda: select_once(owner))
                return False
            if url.path() == "/ui/__review_release__":
                # This route only opens a native dialog. No file path, release
                # data or download can be provided by web content.
                current = self.url()
                owner = self.parent().window() if hasattr(self.parent(), "window") else None
                port = getattr(getattr(owner, "hub", None), "port", None)
                if (is_main and nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked
                        and not getattr(owner, "_smoke", True) and port
                        and getattr(owner, "view", None) is self.parent()
                        and current.path() == "/ui/" and current.fragment() == "/settings"
                        and not url.hasQuery() and not url.hasFragment()
                        and all(u.scheme() == "http" and u.host() == "127.0.0.1"
                                and u.port() == port and not u.userInfo() for u in (current, url))):
                    from hub_runtime.services.updates import open_review
                    QTimer.singleShot(0, lambda: open_review(owner, core.VERSION, ui_text(owner.hub, "uk", "en")))
                return False
            if url.scheme() in ("http", "https") and url.host() not in ("127.0.0.1", "localhost"):
                webbrowser.open(url.toString())
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main)

        def createWindow(self, _type):
            page = Page(self.profile(), self)
            page.urlChanged.connect(lambda u: (webbrowser.open(u.toString()), page.deleteLater()))
            return page


    HAS_WEBENGINE = True


def _motion_allowed():
    """Honor Windows Accessibility > Visual effects, plus the QA fallback."""
    if os.environ.get("HUB_REDUCED_MOTION") == "1":
        return False
    if os.name == "nt":
        import ctypes
        value = ctypes.c_int()
        try:
            if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0):
                return bool(value.value)  # SPI_GETCLIENTAREAANIMATION
        except (AttributeError, OSError):
            pass
    return True


class HubPageScroll(QScrollArea):
    """Pixel-scroll only our page canvases. Keep touchpads and editors native."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._glide = None
        self._allow_glide = _motion_allowed()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.verticalScrollBar().actionTriggered.connect(self._halt)
        self.verticalScrollBar().rangeChanged.connect(self._halt)

    def _halt(self, *_):
        if self._glide is not None:
            self._glide.stop()

    def hideEvent(self, event):
        self._halt()
        super().hideEvent(event)

    def keyPressEvent(self, event):
        self._halt()
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta()
        bar = self.verticalScrollBar()
        if (not self._allow_glide or event.modifiers() or not event.pixelDelta().isNull()
                or event.phase() != Qt.ScrollPhase.NoScrollPhase
                or delta.x() or abs(delta.y()) < 120 or bar.maximum() <= bar.minimum()):
            self._halt()
            return super().wheelEvent(event)
        from PySide6.QtCore import QAbstractAnimation, QPropertyAnimation, QEasingCurve
        if self._glide is None:
            self._glide = QPropertyAnimation(bar, b"value", self)
            self._glide.setDuration(182)
            self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        glide = self._glide
        pos = origin = bar.value()
        if glide.state() == QAbstractAnimation.State.Running and (glide.endValue() - pos) * delta.y() < 0:
            origin = glide.endValue()
        self._halt()
        lines = QApplication.styleHints().wheelScrollLines()
        step = min(bar.pageStep(), round(lines * max(20, bar.singleStep()) * abs(delta.y()) / 120))
        dest = max(bar.minimum(), min(bar.maximum(), origin + (step if delta.y() < 0 else -step)))
        if pos == dest:
            event.ignore()
            return
        glide.setStartValue(pos)
        glide.setEndValue(dest)
        glide.start()
        event.accept()


def _first_layout(w, h):
    """Logical content coordinates shared with the Home widths and breakpoints."""
    side = min(w, 256 if w > 760 else 210)
    viewport = max(0, w - side)
    gutter = 36 if viewport > 630 else 22 if viewport > 460 else 15
    width = max(0, min(900, viewport) - 2 * gutter)
    x = side + (viewport - width) * .5
    title = 34 if viewport > 630 else min(32, max(23, .055 * viewport))
    top = h * .09
    lead = top + title * 1.15 + 49
    below = lead + 168 + (26 if h <= 800 else 48)
    stacked = viewport <= 760
    left_width = width if stacked else (width - 14) * 1.3 / 2.3
    return side, x, width, top, title, lead, below, stacked, left_width


class _StartupSurface(QWidget):
    """Immutable skeleton geometry; no timers, screenshots or per-frame images."""
    def __init__(self, mode, dark, background, parent):
        super().__init__(parent)
        self.setObjectName("startup")
        self.setAccessibleName("AI Sync Hub")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.canvas = QColor(background)
        self.rail = QColor({"graphite": "#17181b", "warm": "#f6f4ef"}.get(mode, "#0f0f11" if dark else "#f7f7f7"))
        self.ink = QColor("#d5d8dc" if dark else "#282d35")
        self.sheet = QColor("#212226" if dark else "#ffffff")
        self.dissolve = 1.0

    def paintEvent(self, event):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPen
        w,h=self.width(),self.height()
        side,x,width,top,title,lead,below,stacked,first=_first_layout(w,h)
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self.dissolve)
        p.fillRect(self.rect(),self.canvas)
        p.fillRect(0,0,side,h,self.rail)
        def shade(alpha):
            c=QColor(self.ink);c.setAlpha(alpha);return c
        def block(x,y,w,h,rad=5,alpha=25):
            if w<=0 or h<=0:return
            p.setPen(Qt.NoPen);p.setBrush(shade(alpha))
            p.drawRoundedRect(QRectF(x,y,w,h),rad,rad)
        def shell(x,y,w,h,r=18):
            if w<=0 or h<=0:return
            p.setBrush(self.sheet);p.setPen(QPen(shade(23),1))
            p.drawRoundedRect(QRectF(x+.5,y+.5,w-1,h-1),r,r)
        block(side-1,0,1,h,0,19);block(22,18,min(111,side-44),16,5,36)
        block(22,43,38,6,3,24)
        for k,width_bar in enumerate((62,69,88,62,76,97,103)):
            y=69+k*35
            if y+18>h-56:break
            block(19,y+8,14,14,4,26);block(44,y+11,min(width_bar,side-70),8,4,27)
        if h>=408:
            block(10,321,side-20,1,0,20)
            block(20,337,min(96,side-36),8,4,28)
        block(10,h-55,side-20,1,0,17)
        for k in (20,55,side-31):block(k,h-37,13,13,4,25)
        if width>=100:
            headline=min(width*.8,title*12)
            block(x+(width-headline)/2,top+6,headline,title*.75,8,37)
            hint=min(width*.67,326)
            block(x+(width-hint)/2,top+title*1.15+12,hint,11,4,20)
            shell(x,lead,width,168,21);block(x+19,lead+24,min(132,width*.56),11,4)
            block(x+15,lead+82,33,31,9,16)
            block(x+width-50,lead+80,35,35,11,21)
            if width>=330:block(x+width-218,lead+83,159,28,11,16)
            block(x+1,lead+125,width-2,1,0,18)
            block(x+16,lead+140,min(94,width*.26),8,4,25)
            other=x if stacked else x+first+14
            columns=[(x,below,first),(other,below+254 if stacked else below,width if stacked else width-first-14)]
            for left,y,span in columns:
                if y>=h:continue
                shell(left,y,span,240)
                block(left+16,y+16,min(103,span-32),10,4,28)
                for j in range(3):
                    r=y+49+j*44
                    block(left+16,r,22,22,7,17)
                    block(left+48,r+3,min((span-66)*.71,173),9,4,24)
                    if left==x:block(left+48,r+17,min((span-66)*.59,150),7,4,14)
        p.end()


class MainWindow(QMainWindow):
    def __init__(self, hub=None, bridge=None, tunnel=None, server=None, *, browser=False, smoke=False, initial_theme="light", initial_mark="orbit"):
        super().__init__()
        self._initial_theme = core.normalize_theme(hub.config.get("theme") if hub is not None else initial_theme)
        self._appearance_key = None
        self._renderer_theme = None
        self._rounded_handle = 0
        self._shell_canvas = QColor('#ffffff')
        # QWebEngine's transparent background makes its QQuickWidget set
        # WA_AlwaysStackOnTop. Then its GPU surface can cover every docked
        # native sibling despite QWidget.raise_(). Use an opaque DWM surface.
        self._alpha_capable = False
        flags = Qt.WindowType
        self._system_frame = os.name=="nt" and QApplication.platformName().lower()=="windows"
        decoration = (flags.CustomizeWindowHint|flags.WindowTitleHint) if self._system_frame else flags.FramelessWindowHint
        self.setWindowFlags(flags.Window|decoration|flags.WindowSystemMenuHint|
                            flags.WindowMinimizeButtonHint|flags.WindowCloseButtonHint)
        self.setObjectName("HubMainWindow")
        self._caption = chrome.CaptionBar(self)
        self.setMenuWidget(self._caption)
        self._warming = hub is None
        self._foreground_pending = False
        self._veil = None
        self.setWindowTitle(f"{core.APP_NAME} Rebuilt {core.VERSION}")
        self.setWindowIcon(app_icon(hub.config.get('icon_variant') if hub else initial_mark))
        self._chrome_refresh()
        # availableGeometry uses logical pixels (already adjusted for DPI and
        # the Windows taskbar). Keep room for the native frame and title bar,
        # and choose the final size *before* showing the intro, not afterwards.
        area = self.screen().availableGeometry()
        width = min(1360, max(1, area.width() - 20))
        height = min(860, max(1, area.height() - 48))
        self.setMinimumSize(min(980, width), min(620, height))
        self.resize(width, height)
        self.move(area.left() + max(0, (area.width() - width - 14) // 2),
                  area.top() + max(0, (area.height() - height - 38) // 2))
        if self._warming:
            self._show_intro()
        else:
            self.attach(hub, bridge, tunnel, server, browser=browser, smoke=smoke)

    def _area_below_caption(self):
        return self.rect().adjusted(0,chrome.HEIGHT,0,0)

    def preview_chrome_theme(self,mode,resolved):
        if mode in ("light","dark","graphite","warm"):
            if resolved!=mode:return
        elif mode!="system" or resolved not in ("light","dark"):
            return
        if self._renderer_theme != (mode,resolved):
            self._renderer_theme=(mode,resolved)
            self._chrome_refresh()

    def _chrome_refresh(self):
        source=getattr(self,"hub",None)
        requested=core.normalize_theme(source.config.get("theme") if source else self._initial_theme)
        if self._renderer_theme is not None:
            requested,resolved=self._renderer_theme
        else:
            dark,_=self._theme(requested)
            resolved=requested if requested in ("warm","graphite") else ("dark" if dark else "light")
        dark,background=self._theme(resolved)
        contrast=chrome.high_contrast()
        name=requested if requested in ("warm","graphite") else ("dark" if dark else "light")
        english=source is not None and ui_text(source,"uk","en")=="en"
        active=(name,english,contrast)
        if active==self._appearance_key:return
        self._appearance_key=active
        self._caption.localize(english)
        self._caption.surface(name)
        bg=background
        if self._shell_canvas!=QColor(bg):
            self._shell_canvas=QColor(bg)
            self.update()
        view=getattr(self,"view",None)
        if view is not None:
            color=QColor(background)
            if view.page().backgroundColor()!=color:view.page().setBackgroundColor(color)

    def paintEvent(self,event):
        # Do not repolish every native child for a palette change. The shell
        # and its caption retain one HWND; only their own paint is invalidated.
        painter=QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(),self._shell_canvas)
        painter.end()

    def showEvent(self,event):
        super().showEvent(event)
        if not self._alpha_capable and QApplication.platformName().lower()=="windows":
            hwnd=int(self.effectiveWinId() or 0)
            if hwnd and hwnd!=self._rounded_handle:
                self._rounded_handle=hwnd
                chrome.request_dwm_round(hwnd)

    def nativeEvent(self,eventType,message):
        kind=bytes(eventType)
        answer=chrome.fixed_window_reply(kind,message,getattr(self,"_system_frame",False))
        if answer is not None:return True,answer
        return super().nativeEvent(eventType,message)

    @staticmethod
    def _theme(mode):
        mode = core.normalize_theme(mode)
        dark = mode in ("dark", "graphite")
        if mode == "system":
            dark = QApplication.palette().window().color().lightness() < 128
        return dark, ("#1b1c1f" if mode == "graphite" else "#0b0b0c") if dark else ("#fbfaf7" if mode=="warm" else "#ffffff")

    def _show_intro(self):
        dark, bg = self._theme(self._initial_theme)
        self._motion = _motion_allowed()
        # On Windows, inserting the first GPU-backed view into an already
        # shown raster widget destroys its HWND. Request Qt's native RHI
        # surface before showing the first HWND. The hidden
        # anchor never submits a frame; WebEngine and the intro share one host.
        if os.name == "nt" and QApplication.platformName().lower() == "windows":
            from PySide6.QtWidgets import QRhiWidget
            self._composition = QRhiWidget(self)
            self._composition.resize(1, 1)
            self._composition.hide()
        self._veil = _StartupSurface(self._initial_theme, dark, bg, self)
        self._veil.setGeometry(self._area_below_caption())
        self.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self,"_veil",None) is not None:
            self._veil.setGeometry(self._area_below_caption())

    def changeEvent(self, event):
        from PySide6.QtCore import QEvent
        super().changeEvent(event)
        if event.type()==QEvent.Type.WindowStateChange and self.isMaximized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMaximized)
            return
        if event.type() in (QEvent.Type.PaletteChange,QEvent.Type.ApplicationPaletteChange):
            if hasattr(self,"_caption"):
                QTimer.singleShot(0,self._chrome_refresh)

    def _after_paint(self):
        # loadFinished may refer to the HTML shell before the module and its
        # first state request finish. Keep a single native loading layer until
        # the actual contents (or an actionable error) have had time to paint.
        if self._veil is None or self._quitting or self.view is None:
            return
        def checked(ready):
            if self._veil is None or self._quitting:
                return
            if ready:
                self._reveal()
            else:
                QTimer.singleShot(24, self._after_paint)
        self.view.page().runJavaScript(
            '''(() => {
                if (!document.querySelector('#root > :not(.boot)')) return false;
                if (!window.__hubFirstFrame) {
                    window.__hubFirstFrame=1;
                    const html = document.documentElement;
                    const motion = __MOTION__ && !matchMedia("(prefers-reduced-motion:reduce)").matches;
                    if (!motion) html.classList.add("hub-still");
                    let settled=false;
                    const settle = () => {
                        if (settled) return;
                        settled=true;
                        requestAnimationFrame(()=>requestAnimationFrame(()=>{window.__hubFirstFrame=2}));
                    };
                    // Bundled typography normally loads before the first composite.
                    // An absent/degraded font must not hold the native window hostage.
                    document.fonts.ready.then(settle, settle);
                    setTimeout(settle,200);
                }
                return window.__hubFirstFrame===2;
            })()'''.replace('__MOTION__', 'true' if self._motion else 'false'), checked)

    def _reveal(self):
        veil = self._veil
        if veil is None or getattr(self, "_revealing", False):
            return
        self._revealing = True
        def release():
            if self._veil is veil:
                self._veil=None
                veil.hide()
                veil.deleteLater()
        if self.view is not None:
            self.view.page().runJavaScript("""
                (() => {
                    const root=document.documentElement;
                    const still=matchMedia('(prefers-reduced-motion:reduce),(forced-colors:active)');
                    const home=document.querySelector('.app > .main .home-page .page-inner');
                    if(window.__hubLaunchPlayed || !home || root.classList.contains('hub-still') || still.matches) return;
                    window.__hubLaunchPlayed=true;
                    const listeners=new AbortController(), {signal}=listeners;
                    const finish=()=>{
                        root.classList.remove('hub-handoff','hub-launch','hub-arrive');
                        listeners.abort();
                        clearTimeout(blur);
                        clearTimeout(stop);
                    };
                    // The materialise stage has its own delays; it doesn't move
                    // the scaffold or extend the handoff filter. Never delay input.
                    root.classList.add('hub-handoff','hub-launch','hub-arrive');
                    const blur=setTimeout(()=>root.classList.remove('hub-handoff'),310);
                    const stop=setTimeout(finish,1410);
                    window.addEventListener('hashchange',finish,{signal});
                    window.addEventListener('pagehide',finish,{signal});
                    window.addEventListener('keydown',finish,{signal,capture:true});
                    window.addEventListener('pointerdown',finish,{signal,capture:true});
                    still.addEventListener('change',finish,{signal});
                    document.addEventListener('visibilitychange',()=>{if(document.hidden)finish();},{signal});
                })()
            """)

        if not self._motion or self.view is None:
            release()
            return
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        veil.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        veil.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent,False)
        veil.setStyleSheet("")
        anim=QVariantAnimation(veil)
        anim.setDuration(135)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        def blend(value):
            veil.dissolve=float(value)
            veil.update()
        anim.valueChanged.connect(blend)
        anim.finished.connect(release)
        veil.transition=anim
        anim.start()

    def prepare_renderer(self, data, profile, theme):
        load_renderer()
        self._web_dir = os.path.join(data, "webui", "profile-" + profile if profile else "main")
        _, background = self._theme(theme)
        self.view = QWebEngineView(self)
        prof = QWebEngineProfile("ai-sync-hub-rebuilt", self)
        prof.setPersistentStoragePath(os.path.join(self._web_dir, "qt"))
        # HTTP assets are local. Keep cookies and local storage intact, not disk caches.
        prof.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        prof.setHttpCacheMaximumSize(16 * 1024 * 1024)
        self.view.setPage(Page(prof, self.view))
        s = self.view.settings()
        for attr in ("LocalStorageEnabled", "JavascriptCanAccessClipboard", "JavascriptCanPaste"):
            try:
                s.setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), True)
            except Exception:
                pass
        # Keep Qt Quick's special topmost composition disabled. This is a
        # full-color interior; Windows handles the outer corner rounding.
        self.view.page().setBackgroundColor(QColor(background))
        self.setCentralWidget(self.view)
        self.view.setFocus(Qt.FocusReason.OtherFocusReason)
        if self._veil is not None:
            self._veil.raise_()

    @Slot(int)
    def _connect_module_catalog(self,generation):
        """Native prompt, scheduled by owner-local API. Renderer never gets input."""
        hub=self.hub
        with hub.module_auth_lock:
            if not hub.module_auth_queued or generation!=hub.module_auth_generation:return
        try:
            if not self._quitting and not hub.module_credential.connected():
                self.bring_to_front()
                language=ui_text(hub,"uk","en")
                hub.module_credential.present(self,language=language)
        finally:
            with hub.module_auth_lock:
                if generation==hub.module_auth_generation:
                    hub.module_auth_queued=False
                else:
                    # A disconnect superseded this exact queued native dialog.
                    hub.module_credential.disconnect()

    def _module_enabled(self, mid):
        from hub_api import module_enabled
        return module_enabled(self.hub, mid)

    def _module_route_changed(self):
        """GUI-thread signal. Disabled panes cannot start new native actions.
        A service already running is not killed here; registry advertises restart.
        """
        host=getattr(self,"_ember",None)
        if host is None:return
        if not self._module_enabled("hub.mistralember"):
            host._hide_embedded()
        for mid,attr in (("hub.skyline","_compass"),("hub.telegram","_telegram")):
            portal=getattr(self,attr,None)
            if portal is not None and not self._module_enabled(mid):
                portal.leave()
        desktop=getattr(self,"_desktop_tabs",None)
        if desktop is not None:
            desktop.set_module_available(self._module_enabled("hub.temperatures"))
        path=host.page.url().fragment()
        if host._local(host.page.url()):
            prefixes=(("hub.mistralember",("/mistralember",)),("hub.telegram",("/telegram",)),
                      ("hub.temperatures",("/desktop/thermal",)),("hub.skyline",("/sky","/control","/memory")),
                      ("hub.model-similarity",("/models/dubias",)))
            if any(not self._module_enabled(mid) and any(path==prefix or path.startswith(prefix+"/")
                       for prefix in routes) for mid,routes in prefixes):
                host._evaluate("location.hash='#/'")

    def _make_module_host(self):
        # Existing Ember Portal owns the shared channel, coordinate conversion,
        # layout script and native geometry interface. Keep those structural
        # facilities even if the Ember feature is off; never configure its engine.
        from ember.host import Portal
        window=self
        class Host(Portal):
            def enabled(self):return window._module_enabled("hub.mistralember")
            def _pane(self,url):return super()._pane(url) if self.enabled() else None
            def _loaded(self,ok):
                if self.enabled():super()._loaded(ok)
            def _discover(self):
                if self.enabled():super()._discover()
            def _start_saved(self):
                if self.enabled():super()._start_saved()
            def background_refresh(self):
                if self.enabled():super().background_refresh()
            def _refresh_skin(self):
                if self.enabled():super()._refresh_skin()
            def show_home(self):
                if self.enabled():super().show_home()
            def select(self,key):
                if self.enabled():super().select(key)
            def appearance(self,setting,value):
                if self.enabled():super().appearance(setting,value)
            def shortcut(self,key):
                if self.enabled():super().shortcut(key)
        return Host(self)

    def _make_route_portal(self, cls, mid):
        window=self
        class Guarded(cls):
            def current(self):
                return super().current() if window._module_enabled(mid) else ""
        return Guarded(self,self._ember)

    def _make_thermal_portal(self):
        from desktop_apps import DesktopPortal
        window=self
        class Guarded(DesktopPortal):
            def __init__(self,*args):
                self._module_suspended=False
                self._module_hidden=set()
                super().__init__(*args)
            def enabled(self):return window._module_enabled("hub.temperatures")
            def set_module_available(self,available):
                """Soft-disable every owned window without destroying its detached layout."""
                if self.closing or self._module_suspended == (not available):return
                self._module_suspended=not available
                if not available:
                    self.clear_native_gesture()
                    self._pause_native_navigation()
                    self.clear_target()
                    for key,frame in tuple(self.frames.items()):
                        if frame.floating:
                            frame.dragger.clear()
                            if not frame.isHidden():self._module_hidden.add(key)
                            frame.hide()
                    for frame in tuple(self._retiring):frame.hide()
                    self.route()
                    return
                self.route()
                for key in tuple(self._module_hidden):
                    frame=self.frames.get(key)
                    if frame is not None and frame.floating and frame.isHidden():
                        flag=Qt.WidgetAttribute.WA_ShowWithoutActivating
                        old=frame.testAttribute(flag)
                        frame.setAttribute(flag,True)
                        try:frame.show()
                        finally:frame.setAttribute(flag,old)
                self._module_hidden.clear()
                self.host._evaluate("window.dispatchEvent(new Event('desktop-refresh-layout'))")
            def focus(self,key):
                if self.enabled():return super().focus(key)
            def warm(self):
                if self.enabled():super().warm()
            def current(self):return super().current() if self.enabled() else None
            def _native_destination(self):return super()._native_destination() if self.enabled() else ""
            def _native_child_scope(self):return self.enabled() and super()._native_child_scope()
            def activate_thermal_child(self,verified,generation,kind):
                if self.enabled():return super().activate_thermal_child(verified,generation,kind)
                return False
            def activate_thermal_native(self,verified,generation=None,kind="main"):
                if self.enabled():return super().activate_thermal_native(verified,generation,kind)
                return False
            def _consume_local_temperature(self):
                if self.enabled():return super()._consume_local_temperature()
                self._pause_native_navigation()
            def layout(self,data):
                if self.enabled():return super().layout(data)
            def show_panel(self,key):
                if self.enabled():return super().show_panel(key)
            def navigate(self):
                if self.enabled():return super().navigate()
            def detach(self,key,point=None,held=False):
                if self.enabled():return super().detach(key,point,held)
            def split_bundle(self,direction=1,point=None,horizontal=None,held=False):
                if self.enabled():return super().split_bundle(direction,point,horizontal,held)
        return Guarded(self,self._ember)

    def attach(self, hub, bridge, tunnel, server, *, browser=False, smoke=False):
        self.hub, self.bridge, self.tunnel, self.server = hub, bridge, tunnel, server
        self._warming = False
        self._restarting = False
        self._quitting = False
        self._browser = browser
        self._smoke = smoke
        self._shell_proc = None
        self._shell_timer = QTimer(self)
        self._shell_timer.timeout.connect(self._check_external)
        self._web_dir = os.path.join(hub.paths.data, "webui", "profile-" + hub.profile if hub.profile else "main")
        self.tray = None
        key = hub.config.get("access_key") or ""
        self.url = f"http://127.0.0.1:{hub.port}/ui/?k={key}#/"
        self._chrome_refresh()
        if HAS_WEBENGINE:
            if getattr(self, "view", None) is None:
                self.prepare_renderer(hub.paths.data, hub.profile, hub.config.get("theme"))
            from PySide6.QtWebEngineCore import QWebEngineScript
            from hub_locale_ui import settings as language_state, setup_script, present as sync_language
            language_script = QWebEngineScript()
            language_script.setName("Hub device language")
            language_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            language_script.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
            language_script.setRunsOnSubFrames(False)
            language_script.setSourceCode(setup_script(hub.port, language_state(self)))
            self.view.page().scripts().insert(language_script)
            self.view.loadFinished.connect(lambda ok: sync_language(self) if ok else None)
            # Isolated, presentation-only route integration. Load the Ember engine
            # and its assets only after the first native tab is selected.
            self._ember = None
            try:
                from hub_optional_runtime import native_enabled
                if native_enabled(hub, "hub.mistralember"):
                    self._ember = self._make_module_host()
            except Exception as exc:
                hub.log.add("warning", "MistralEmber: " + type(exc).__name__, "warn")
                if smoke:
                    print("Ember bridge unavailable:", type(exc).__name__, flush=True)
            self._compass = None
            if self._ember is not None and self._module_enabled("hub.skyline"):
                try:
                    from compass import Portal as CompassPortal
                    self._compass = self._make_route_portal(CompassPortal, "hub.skyline")
                except Exception as exc:
                    hub.log.add("warning", "Compass: " + type(exc).__name__, "warn")
            self._telegram = None
            if self._ember is not None and self._module_enabled("hub.telegram"):
                try:
                    from telegram_mod import Portal as TelegramPortal
                    self._telegram = self._make_route_portal(TelegramPortal, "hub.telegram")
                except Exception as exc:
                    hub.log.add("warning","Telegram: "+type(exc).__name__,"warn")
            self._desktop_tabs = None
            if self._ember is not None and self._module_enabled("hub.temperatures"):
                try:
                    self._desktop_tabs = self._make_thermal_portal()
                except Exception as exc:
                    hub.log.add("warning", "Desktop tabs: " + type(exc).__name__, "warn")
            if self._veil is not None:
                self._veil.raise_()
                QTimer.singleShot(10000, self._reveal)
            self._load_tries = 0

            def on_loaded(ok):                   # сервер API міг ще не встигнути стартувати — пробуємо ще
                if ok:
                    self._load_tries = 0
                    self._build = core.ui_build()
                    self._appearance_key=None
                    self._chrome_refresh()
                    # No delay on reload. On cold start wait until Chromium has
                    # committed a page before peeling off the native loading layer.
                    if self._veil is not None:
                        self._after_paint()
                if not ok and self._load_tries < 40:
                    self._load_tries += 1
                    QTimer.singleShot(500, lambda: self.view.load(QUrl(self.url)))
            def before_load():
                self._renderer_theme=None
            self.view.loadStarted.connect(before_load)
            self.view.loadFinished.connect(on_loaded)
            self._build = core.ui_build(0)
            for seq in ("F5", "Ctrl+R"):
                try:
                    QShortcut(QKeySequence(seq), self, activated=self.reload_ui)
                except Exception:
                    pass
            QTimer.singleShot(0, lambda: self.view.load(QUrl(self.url)))
        else:
            self.view = None
            self._build = core.ui_build(0)
            QTimer.singleShot(0, self.open_external)
        if not smoke:
            core.ensure_sound_files(hub.paths.data)
            self._setup_tray()
        bridge.notify_sig.connect(self._notify)
        bridge.show_window_sig.connect(self.bring_to_front)
        bridge.restart_sig.connect(self.schedule_restart)
        bridge.icon_sig.connect(self._apply_icon)
        bridge.appearance_sig.connect(self._chrome_refresh)
        bridge.modules_changed_sig.connect(self._module_route_changed)
        bridge.module_catalog_auth_sig.connect(self._connect_module_catalog)
        self._appearance_timer = QTimer(self)
        self._appearance_timer.setInterval(15000)
        self._appearance_timer.timeout.connect(self._chrome_refresh)
        self._appearance_timer.start()
        # звуки й сповіщення про події хаба
        if getattr(hub, "chats", None) is not None:
            hub.chats.on_change(self._on_chat_event)
        hub.approvals.listeners.append(self._on_approval)
        if getattr(hub, "questions", None) is not None:
            hub.questions.listeners.append(self._on_question)
        self._played = set()


    # ── нативна легка оболонка HubShell.exe (або браузер як резерв) ─────────
    def _owned_window(self, close=False):
        """Only focus/close a window belonging to the child this instance started."""
        proc = self._shell_proc
        if os.name != "nt" or proc is None or proc.poll() is not None:
            return False
        import ctypes
        from ctypes import wintypes as wt
        user = ctypes.WinDLL("user32", use_last_error=True)
        callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        user.EnumWindows.argtypes = (callback, wt.LPARAM)
        user.GetWindowThreadProcessId.argtypes = (wt.HWND, ctypes.POINTER(wt.DWORD))
        user.IsWindowVisible.argtypes = (wt.HWND,)
        user.ShowWindow.argtypes = (wt.HWND, ctypes.c_int)
        user.SetForegroundWindow.argtypes = (wt.HWND,)
        user.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        found = []

        @callback
        def visit(hwnd, _):
            pid = wt.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == proc.pid and user.IsWindowVisible(hwnd):
                found.append(hwnd)
                return False
            return True

        user.EnumWindows(visit, 0)
        if not found or proc.poll() is not None:
            return False
        hwnd = found[0]
        if close:
            return bool(user.PostMessageW(hwnd, 0x0010, 0, 0))  # WM_CLOSE
        user.ShowWindow(hwnd, 9)  # SW_RESTORE
        user.SetForegroundWindow(hwnd)
        return True

    def open_external(self):
        if self._quitting or self._smoke:
            return
        if self._shell_proc is not None and self._shell_proc.poll() is None:
            # During startup the process can already exist without a visible HWND.
            # Do not launch a second process in that interval.
            self._owned_window()
            return

        root_dir = os.path.dirname(os.path.dirname(HERE))
        shell = os.path.join(root_dir, "_system", "shell", "HubShell.exe")
        native = not self._browser
        try:
            os.makedirs(self._web_dir, exist_ok=True)
            if native:
                if os.name != "nt" or not os.path.isfile(shell):
                    raise FileNotFoundError(ui_text(self.hub, "Не знайдено HubShell для Windows.", "HubShell for Windows was not found."))
                cmd = [shell, f"--url={self.url}", f"--data-dir={os.path.join(self._web_dir, 'native')}",
                       f"--title={core.APP_NAME} Rebuilt {core.VERSION}", "--appid=AI.SyncHub.Rebuilt",
                       "--width=1360", "--height=860"]
                icon = os.path.join(HERE, "icon.ico")
                if os.path.isfile(icon):
                    cmd.append(f"--icon={icon}")
                self._shell_proc = subprocess.Popen(cmd, cwd=os.path.dirname(shell))
            else:
                browser = _find_browser()
                if not browser:
                    raise FileNotFoundError(ui_text(self.hub, "Не знайдено Edge або Chrome.", "Edge or Chrome was not found."))
                # A dedicated profile prevents hand-off to an unrelated browser and
                # lets us supervise the application window rather than the user's tabs.
                self._shell_proc = subprocess.Popen(
                    [browser, f"--user-data-dir={os.path.join(self._web_dir, 'browser')}",
                     "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
                     f"--app={self.url}", "--window-size=1360,860"],
                    creationflags=core.CREATE_NO_WINDOW,
                )
        except OSError:
            self._launch_failed()
            return
        self._shell_timer.start(500)
        self.hide()

    def _launch_failed(self):
        self._shell_timer.stop()
        self._quitting = True
        QMessageBox.warning(None, core.APP_NAME,
                            ui_text(self.hub, "Не вдалося відкрити вікно. Спробуйте запустити app.pyw з параметром --qt-webengine.", "The window could not open. Try running app.pyw with --qt-webengine."))
        QApplication.exit(1)

    def _check_external(self):
        proc = self._shell_proc
        if self._quitting or proc is None or proc.poll() is None:
            return
        self._shell_timer.stop()
        self._shell_proc = None
        if proc.returncode:
            self._launch_failed()
        elif self.tray is None or not self.hub.config.get("tray_on_close", False):
            self.quit_app()

    def _setup_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(app_icon(self.hub.config.get('icon_variant')), self)
        tray.setToolTip(f"{core.APP_NAME} Rebuilt {core.VERSION}")
        menu = QMenu(self)
        open_act = menu.addAction("", self.bring_to_front)
        ember_act = menu.addAction("MistralEmber", self._ember.show_home) if getattr(self,"_ember",None) else None
        self.pause_act = QAction("", self)
        self.pause_act.triggered.connect(lambda: self.hub.set_accepting(not self.hub.accepting))
        menu.addAction(self.pause_act)
        menu.addSeparator()
        reload_act = menu.addAction("", self.reload_ui) if HAS_WEBENGINE else None
        restart_act = menu.addAction("", self.schedule_restart)
        quit_act = menu.addAction("", self.quit_app)

        def refresh_labels():
            def tr(uk, en):
                return ui_text(self.hub, uk, en)
            open_act.setText(tr("Відкрити AI Sync Hub Rebuilt", "Open AI Sync Hub Rebuilt"))
            if ember_act:
                label = "MistralEmber"
                if self._ember and self._ember._configured:
                    from ember import engine
                    if engine.SERVER.get("obj"):
                        label += "  ·  127.0.0.1:" + str(engine.SERVER["port"])
                ember_act.setText(label)
                ember_act.setVisible(self._module_enabled("hub.mistralember"))
            self.pause_act.setText(tr("Призупинити доступ агентів", "Pause agent access")
                                   if self.hub.accepting else tr("Відновити доступ агентів", "Resume agent access"))
            if reload_act is not None:
                reload_act.setText(tr("Оновити інтерфейс (F5)", "Reload interface (F5)"))
            restart_act.setText(tr("Перезапустити", "Restart"))
            quit_act.setText(tr("Вийти", "Quit"))

        menu.aboutToShow.connect(refresh_labels)
        refresh_labels()
        tray.setContextMenu(menu)
        tray.activated.connect(lambda r: self.bring_to_front() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        tray.messageClicked.connect(self._notify_clicked)
        tray.show()
        self.tray = tray
        self.bridge.tray_sig.connect(self._tray_message)
        core.set_tray_notifier(lambda title, text: self.bridge.tray_sig.emit(str(title)[:64], str(text)[:220]))

    @Slot(str, str)
    def _tray_message(self, title, text):
        if self.tray:
            self.tray.showMessage(title, text, app_icon(self.hub.config.get('icon_variant')), 4500)

    def _notify_clicked(self):
        """Клік по сповіщенню Windows: показати вікно і відкрити чат, про який було сповіщення."""
        self.bring_to_front()
        route = getattr(self, "_notify_route", "")
        if route and HAS_WEBENGINE and getattr(self, "view", None) is not None:
            try:
                self.view.page().runJavaScript(f"location.hash = {route!r};")
            except Exception:
                pass

    @Slot(str, str)
    def _notify(self, title, text):
        if self.isActiveWindow():
            return
        core.notify(title, text, bool(self.hub.config.get("notifications", True)))

    # ── події хаба (потоки API) ─────────────────────────────────────────────
    def _on_chat_event(self, payload):
        pl = payload or {}
        msg = pl.get("message") or {}
        key = f"{pl.get('chat', '')}:{msg.get('id', '')}"
        if pl.get("event") == "message" and pl.get("is_new") and msg.get("sender") == "ai" and key not in self._played:
            self._played.add(key)
            core.play_sound("message", bool(self.hub.config.get("sound_message", True)), self.hub.paths.data)
            # 5.9: системне сповіщення Windows про відповідь агента, коли вікно програми не на передньому плані
            try:
                cid = str(pl.get("chat") or "")
                c = self.hub.chats.get(cid) if getattr(self.hub, "chats", None) is not None else None
                name = (c or {}).get("name") or ui_text(self.hub, "Агент", "Agent")
                body = " ".join(str(msg.get("text") or "").split())
                body = body.replace("**", "").replace("`", "")
                self._notify_route = "/chat/" + cid if cid else ""
                self.bridge.notify(name + ui_text(self.hub, " — нова відповідь", " — new reply"), (body[:200] + "…") if len(body) > 200 else (body or ui_text(self.hub, "Агент надіслав повідомлення", "The agent sent a message")))
            except Exception:
                pass

    def _on_approval(self, rec):
        if rec.get("state") == "pending":
            core.play_sound("approval", bool(self.hub.config.get("sound_approval", True)), self.hub.paths.data)
            core.notify(ui_text(self.hub, "Агент просить дозвіл", "Agent requests permission"), str(rec.get("text") or "")[:200], bool(self.hub.config.get("notifications", True)))

    def _on_question(self, kind, item):
        if kind == "created":
            # 5.2.2: питання — це НЕ запит дозволу, тому окремий звук і окремий перемикач.
            core.play_sound("question", bool(self.hub.config.get("sound_question", True)), self.hub.paths.data)
            core.notify(ui_text(self.hub, "Агент чекає вашої відповіді", "Agent is waiting for your reply"), str((item or {}).get("text") or "")[:180], bool(self.hub.config.get("notifications", True)))

    # ── вікно ───────────────────────────────────────────────────────────────
    def reload_ui(self):
        """Перечитати інтерфейс із диска (F5). Потрібно після правок CSS/JS."""
        if not HAS_WEBENGINE or getattr(self, "view", None) is None:
            return
        try:
            self._build = core.ui_build(0)
            self.view.load(QUrl(self.url))
        except Exception:
            pass

    def bring_to_front(self):
        if self._quitting or self._smoke:
            return
        if not HAS_WEBENGINE:
            self.open_external()
            return
        # Coalesce duplicate tray signals, but a *new* minimize or hide is
        # always a new restore request, even inside the debounce interval.
        if self._foreground_pending and self.isVisible() and not self.isMinimized():
            return
        if not self._foreground_pending:
            self._foreground_pending = True
            QTimer.singleShot(160, self._unlock_foreground)
        # Remove the minimized bit only. showNormal() also discards maximized
        # state and can briefly render two different viewport layouts.
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        if not self.isVisible():
            self.show()
        if not self.isActiveWindow():
            self.raise_()
            self.activateWindow()
        # Refresh explicitly via F5. Never navigate a live web view on restore.

    def _unlock_foreground(self):
        self._foreground_pending = False

    def _apply_icon(self):
        ic = app_icon(self.hub.config.get('icon_variant'))
        self.setWindowIcon(ic)
        try:
            QApplication.setWindowIcon(ic)
        except Exception:
            pass
        if self.tray is not None:
            self.tray.setIcon(ic)
        portal=getattr(self,"_desktop_tabs",None)
        if portal:
            for frame in portal.frames.values():
                frame.setWindowIcon(ic)
        if not self._smoke and not self.hub.profile and QApplication.platformName().lower()=="windows":
            from desktop_mark import schedule
            schedule(self.hub.config.get("icon_variant"))

    def schedule_restart(self):
        if self._restarting:
            return
        self._restarting = True
        QTimer.singleShot(300, self.quit_app)

    def quit_app(self):
        if self._quitting or getattr(self, "_confirming_quit", False):
            return
        if getattr(self, "_ember", None):
            self._confirming_quit = True
            try:
                if not self._ember.approve_quit():
                    self._restarting = False
                    return
            finally:
                self._confirming_quit = False
        self._commit_quit()

    def _commit_quit(self):
        self._quitting = True
        QApplication.quit()

    def dispose(self):
        """Release UI resources before the API and the instance lock are closed."""
        credential=getattr(self.hub,"module_credential",None)
        if credential is not None:credential.disconnect()
        self._quitting = True
        self._shell_timer.stop()
        core.set_tray_notifier(None)
        if self.tray is not None:
            self.tray.hide()
        if self.view is not None:
            from PySide6.QtCore import QCoreApplication, QEvent
            if getattr(self,"_telegram",None):
                self._telegram.dispose()
                self._telegram=None
            if getattr(self, "_compass", None):
                self._compass.dispose()
                self._compass = None
            if getattr(self, "_desktop_tabs", None):
                self._desktop_tabs.dispose()
                self._desktop_tabs = None
            if getattr(self, "_ember", None):
                self._ember.dispose()
                self._ember = None
            self.view.stop()
            self.view.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.view = None
        proc = self._shell_proc
        if proc is not None and proc.poll() is None:
            self._owned_window(close=True)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.hub.log.add("warning", ui_text(self.hub, "Вікно ще відкрите. Закрийте його вручну.", "The window is still open. Close it manually."), "warn")
                return False
        return True

    def closeEvent(self, event):
        if getattr(self, "_warming", False):
            self._intro_cancelled = True
            event.accept()
            return
        # X and Alt+F4 are real quits. Preserve the ordinary draft check and
        # owned-process shutdown path; never silently redirect to the tray.
        if not self._quitting:
            self.quit_app()
        if self._quitting:
            event.accept()
        else:
            event.ignore()
