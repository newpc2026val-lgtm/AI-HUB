"""Program-owned, QWidget window controls for the main Hub only."""
import ctypes
import os
from pathlib import Path
from ctypes import wintypes
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPalette, QPen, QShortcut
from PySide6.QtWidgets import QAbstractButton, QApplication, QSizePolicy, QWidget

EDGE=5
HEIGHT=30
CORNER_RADIUS=12.0
PALETTES={
    "light": ("#f7f8fa", "#222b36", "#617184", "#e9edf2", "#9aa6b2", "#dae1e8"),
    "warm": ("#f3eee4", "#382f29", "#74655a", "#e9e0d5", "#a59b91", "#e4dbce"),
    "dark": ("#111416", "#ebeff3", "#9eaab6", "#293037", "#73818d", "#283136"),
    "graphite": ("#202327", "#e4e8ed", "#a2a9b0", "#31373f", "#7e8893", "#3a4048"),
}

def high_contrast():
    if os.name!="nt":
        return False
    class HC(ctypes.Structure):
        _fields_=[("size",wintypes.UINT),("flags",wintypes.DWORD),("scheme",wintypes.LPWSTR)]
    d=HC(ctypes.sizeof(HC),0,None)
    try:
        return bool(ctypes.windll.user32.SystemParametersInfoW(0x0042,d.size,ctypes.byref(d),0) and d.flags&1)
    except (AttributeError,OSError):
        return True

def antialias_available():
    """Permit transparent antialiased corners, never a translucent window interior."""
    if os.name!="nt" or QApplication.platformName().lower()!="windows" or high_contrast():
        return False
    try:
        enabled=wintypes.BOOL(0)
        return ctypes.windll.dwmapi.DwmIsCompositionEnabled(ctypes.byref(enabled))==0 and bool(enabled.value)
    except (AttributeError,OSError):
        return False

def soft_window_path(rect,top_only=False):
    """One continuous, sub-pixel curve; never a bitmap window region."""
    r=QRectF(rect);radius=min(CORNER_RADIUS,r.width()/2,r.height()/2)
    if top_only:r.adjust(0,0,0,radius*2+1)
    path=QPainterPath();path.addRoundedRect(r,radius,radius)
    return path

def request_dwm_round(hwnd):
    """Only the documented hint for opaque Windows 11 composited windows."""
    if os.name!="nt" or QApplication.platformName().lower()!="windows" or not hwnd:
        return False
    try:
        api=ctypes.windll.dwmapi.DwmSetWindowAttribute
        api.argtypes=(wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD)
        api.restype=ctypes.c_long
        prefer=ctypes.c_int(2)  # DWMWCP_ROUND
        return api(hwnd,33,ctypes.byref(prefer),ctypes.sizeof(prefer))==0
    except (AttributeError,OSError):
        return False

def _colors(mode):
    if high_contrast():
        p=QApplication.palette()
        return tuple(p.color(g,r) for g,r in (
            (QPalette.ColorGroup.Active,QPalette.ColorRole.Window),
            (QPalette.ColorGroup.Active,QPalette.ColorRole.WindowText),
            (QPalette.ColorGroup.Active,QPalette.ColorRole.WindowText),
            (QPalette.ColorGroup.Active,QPalette.ColorRole.Button),
            (QPalette.ColorGroup.Disabled,QPalette.ColorRole.ButtonText),
            (QPalette.ColorGroup.Active,QPalette.ColorRole.WindowText)))
    return tuple(QColor(c) for c in PALETTES.get(mode,PALETTES["light"]))

class CaptionButton(QAbstractButton):
    def __init__(self,bar,mark):
        super().__init__(bar)
        self.bar=bar
        self.mark=mark
        self.pointer_over=False
        self.keyboard_focus=False
        self.setObjectName("HubCaption-"+mark)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAutoRepeat(False)

    def enterEvent(self,event):
        self.pointer_over=True
        super().enterEvent(event)
        self.update()

    def leaveEvent(self,event):
        self.pointer_over=False
        super().leaveEvent(event)
        self.update()

    def focusInEvent(self,event):
        self.keyboard_focus=event.reason() in (Qt.FocusReason.TabFocusReason,Qt.FocusReason.BacktabFocusReason,Qt.FocusReason.ShortcutFocusReason)
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self,event):
        self.keyboard_focus=False
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self,event):
        if self.hasFocus() and event.key() in (Qt.Key.Key_Space,Qt.Key.Key_Return,Qt.Key.Key_Enter):
            self.keyboard_focus=True
        if self.isEnabled() and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            self.click();event.accept();return
        super().keyPressEvent(event)

    def paintEvent(self,event):
        bar=self.bar;p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active=self.isEnabled()
        color=QColor(bar.ink if active else bar.quiet)
        if active and (self.pointer_over or self.isDown()) and not bar.contrast:
            if self.mark=="close":
                color=QColor("#ff8797" if bar.dark else "#b94459")
            else:
                color=QColor("#fbfdff" if bar.dark else "#466f7c")
        elif active and not bar.contrast:
            color=QColor("#b8c3cc" if bar.dark else "#566773")
        if self.hasFocus() and self.keyboard_focus:
            p.setPen(QPen(bar.ink,1.1));p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(3,3,-3,-3),5,5)
        p.translate(self.width()/2,self.height()/2)
        p.setPen(QPen(color,1.16,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.mark=="minimum":p.drawLine(QPointF(-4.5,.25),QPointF(4.5,.25))
        elif self.mark=="maximum":
            if bar.hub.isMaximized():
                p.drawRoundedRect(QRectF(-2.3,-4.6,6.7,6.7),.9,.9)
                p.setBrush(bar.canvas);p.drawRoundedRect(QRectF(-4.2,-2.4,6.7,6.7),.9,.9)
            else:p.drawRoundedRect(QRectF(-4,-4,8,8),1.1,1.1)
        else:
            p.drawLine(QPointF(-3.65,-3.65),QPointF(3.65,3.65))
            p.drawLine(QPointF(3.65,-3.65),QPointF(-3.65,3.65))
        p.end()

class CaptionBar(QWidget):
    def __init__(self,window):
        super().__init__(window)
        self.hub=window
        self.setObjectName("HubCaption")
        family="Segoe UI" if os.name=="nt" else self.font().family()
        inter=Path(__file__).resolve().parent/"ember/fonts/Inter-Medium.ttf"
        if inter.is_file():
            key=QFontDatabase.addApplicationFont(str(inter))
            if key>=0:
                names=QFontDatabase.applicationFontFamilies(key)
                if names:family=names[0]
        caption_font=QFont(family)
        # Qt's offscreen/minimal plugin (and some remote Windows sessions) can
        # have no platform font database. Register the existing Windows UI font
        # only when a basic glyph is missing; never download or package it.
        if os.name=="nt" and not QFontMetrics(caption_font).inFontUcs4(ord("A")):
            local=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"Fonts/segoeui.ttf"
            if local.is_file():
                key=QFontDatabase.addApplicationFont(str(local))
                names=QFontDatabase.applicationFontFamilies(key) if key>=0 else []
                if names:caption_font=QFont(names[0])
        self.setFont(caption_font)
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.buttons=[CaptionButton(self,k) for k in ("minimum","maximum","close")]
        self.buttons[0].clicked.connect(lambda: caption_action(window,"minimize"))
        self.buttons[1].clicked.connect(self.toggle_size)
        self.buttons[2].clicked.connect(lambda: caption_action(window,"close"))
        self.alt_close=QShortcut(QKeySequence("Alt+F4"),window)
        self.alt_close.activated.connect(lambda: caption_action(window,"close"))
        self.localize(False)
        self.surface("light")
        self.drag=None
        window.windowTitleChanged.connect(lambda *_: self.update())
        window.windowIconChanged.connect(lambda *_: self.update())

    def localize(self,en):
        self._en=en
        en_labels=("Minimize","Restore" if self.hub.isMaximized() else "Maximize","Close")
        ua_labels=("Згорнути","Відновити" if self.hub.isMaximized() else "Розгорнути","Закрити")
        for button,name in zip(self.buttons,en_labels if en else ua_labels):
            button.setAccessibleName(name)
        self.setAccessibleName("Window controls" if en else "Кнопки вікна")

    def surface(self,mode):
        self.contrast=high_contrast()
        self.dark=mode in ("dark","graphite")
        self.canvas,self.ink,self.muted,self.hover,self.quiet,self.stroke=_colors(mode)
        self.update()
        for b in self.buttons:b.update()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Thermal dock may collapse the whole app to a 64-DIP sidebar.
        # Keep a real drag strip and all three glyphs inside that viewport.
        reserve=min(16,max(8,self.width()//5))
        inset=5 if self.width()>170 else 0
        w=min(39,max(10,(self.width()-reserve-inset)//3))
        for i,b in enumerate(self.buttons):
            b.setGeometry(self.width()-inset-w*(3-i),EDGE,w,HEIGHT-EDGE-1)

    def paintEvent(self,event):
        p=QPainter(self)
        if self.hub._alpha_capable:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillPath(soft_window_path(self.rect(),top_only=True),self.canvas)
        else:p.fillRect(self.rect(),self.canvas)
        p.fillRect(0,self.height()-1,self.width(),1,self.stroke)
        art=self.hub.windowIcon()
        if self.buttons[0].x()>=32:art.paint(p,11,10,16,16)
        f=self.font();f.setPointSizeF(9);f.setWeight(QFont.Weight.DemiBold);p.setFont(f)
        p.setPen(self.ink)
        w=max(0,self.buttons[0].x()-47)
        text=p.fontMetrics().elidedText(self.hub.windowTitle(),Qt.TextElideMode.ElideRight,w)
        p.drawText(QRect(34,4,w,30),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,text)
        p.end()

    def toggle_size(self):
        if self.hub.isMaximized():self.hub.showNormal()
        else:self.hub.showMaximized()
        self.localize(getattr(self,"_en",False));self.buttons[1].update()

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.toggle_size()
        event.accept()

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            handle=self.hub.windowHandle()
            if not (handle and handle.startSystemMove()):
                self.drag=event.globalPosition().toPoint()-self.hub.pos()
            event.accept()
        else:super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.drag is not None and event.buttons()&Qt.MouseButton.LeftButton:
            self.hub.move(event.globalPosition().toPoint()-self.drag);event.accept()
        else:super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        self.drag=None
        super().mouseReleaseEvent(event)

def caption_action(window,action):
    """Send the standard caption command to our own top-level HWND. Windows
    chooses the transition, subject to the user's OS animation preference."""
    if action not in ("minimize","close"):return
    if getattr(window,"_system_frame",False):
        hwnd=int(window.effectiveWinId() or 0)
        if hwnd:
            post=ctypes.windll.user32.PostMessageW
            post.argtypes=(wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM)
            post.restype=wintypes.BOOL
            if post(hwnd,0x0112,0xf020 if action=="minimize" else 0xf060,0):return
    if action=="minimize":window.showMinimized()
    else:window.close()

def fixed_window_reply(kind,address,system_frame=False):
    """Let Windows resize corners/edges; preserve the program-owned caption and Qt client region."""
    if os.name!="nt" or kind not in (b"windows_generic_MSG",b"windows_dispatcher_MSG"):
        return None
    msg=wintypes.MSG.from_address(int(address))
    if system_frame and msg.message==0x0083:
        # Native caption/minimize styles retained for DWM. Remove only the
        # standard NC inset: Hub draws its own title controls in the client.
        return 0  # WM_NCCALCSIZE, valid for either form
    if msg.message==0x0084:
        if not system_frame:return None
        user=ctypes.windll.user32;rect=wintypes.RECT()
        if not user.GetWindowRect(msg.hWnd,ctypes.byref(rect)):return 1
        x=ctypes.c_short(msg.lParam&0xffff).value;y=ctypes.c_short((msg.lParam>>16)&0xffff).value
        try:edge=max(5,round(6*user.GetDpiForWindow(msg.hWnd)/96))
        except Exception:edge=6
        left=x<rect.left+edge;right=x>=rect.right-edge;top=y<rect.top+edge;bottom=y>=rect.bottom-edge
        if top and left:return 13
        if top and right:return 14
        if bottom and left:return 16
        if bottom and right:return 17
        if left:return 10
        if right:return 11
        if top:return 12
        if bottom:return 15
        return 1
    return None
