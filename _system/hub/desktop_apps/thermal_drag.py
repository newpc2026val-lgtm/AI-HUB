"""Thermal-only floating surfaces, drag feedback and accessible widget controls."""
from __future__ import annotations
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QEvent, QTimer, QVariantAnimation, QEasingCurve, QSignalBlocker
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget, QSizePolicy, QLabel, QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QTextEdit, QScrollBar, QAbstractItemView, QGraphicsOpacityEffect
from PySide6.QtCore import QPropertyAnimation
from .thermal_geometry import closest_screen, icon_grid, work_area, safe_point, snap_point, mini_size

def screen_at(point, fallback):
    return QApplication.screenAt(point) or closest_screen(point,QApplication.screens()) or fallback

class EdgeCue(QWidget):
    """Animated in-window glow; transparent to hit testing and no additional HWND."""
    def __init__(self, native, owner):
        super().__init__(native)
        self.owner=owner
        self.edge="right"
        self.level=0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.anim=QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self._level)
        self.anim.finished.connect(self._done)
        self.hide()

    def together(self, side=None):
        if side is not None:
            self.edge=side
            self.follow()
            self.show()
            self.raise_()
        end=1.0 if side else 0.0
        if self.anim.state()==self.anim.State.Running and self.anim.endValue()==end:return
        self.anim.stop()
        if self.owner.reduced or self.level==end:
            self._level(end)
            self._done()
        else:
            with QSignalBlocker(self.anim):
                self.anim.setCurrentTime(0)
                self.anim.setDuration(150 if side else 120)
                self.anim.setStartValue(self.level)
                self.anim.setEndValue(end)
            self.anim.start()

    def follow(self):
        self.setGeometry(self.parentWidget().rect())

    def _level(self,value):
        self.level=float(value)
        self.update()

    def _done(self):
        if self.level<.005:self.hide()

    def paintEvent(self,event):
        if self.level<=0:return
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        side=self.edge
        if side in ("top","bottom"):
            if side=="bottom":
                p.translate(self.width(),0);p.rotate(90)
            else:
                p.translate(0,self.height());p.rotate(-90)
            across,along=self.height(),self.width()
            right=True
        else:
            across,along=self.width(),self.height()
            right=side=="right"
        axis=p.transform()
        x=across-3 if right else 3
        light=self.owner.theme not in ("dark","graphite")
        tone=QColor("#2867bd" if light else "#71dfff")
        shade=QColor("#2688bc" if light else "#4d9cff")
        width=min(53,across//2)
        h=max(40,along)
        p.translate(float(x),h*.5)
        p.scale(1,h/max(1,1.55*width))
        def tint(c,a):
            t=QColor(c)
            t.setAlphaF(max(0,min(1,a*self.level)))
            return t
        fill=QRadialGradient(0,0,width)
        for stop,alpha in ((0,.56),(.27,.32),(.53,.14),(.79,.03),(1.,0.)):
            fill.setColorAt(stop,tint(shade,alpha))
        p.fillRect(QRectF(-width,-width,width*2,width*2),fill)
        p.setTransform(axis)
        core=QLinearGradient(x,0,x,along)
        for stop,alpha in ((0.,0.),(.16,.28),(.42,.93),(.58,.93),(.84,.28),(1.,0.)):
            core.setColorAt(stop,tint(tone,alpha))
        p.setPen(QPen(core,1.85,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x,4),QPointF(x,max(4,along-4)))
        p.end()


class FrozenSurface(QWidget):
    """Own temperature pixels only. Anchor them while the final layout settles."""
    def __init__(self,parent,picture,edge,color):
        super().__init__(parent)
        self.picture=picture
        self.edge=edge
        self.color=color
        self.motion=None
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("")
        self.follow()
        self.show()
        self.raise_()

    def follow(self):
        self.setGeometry(self.parentWidget().rect())

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        mask=QPainterPath()
        mask.addRoundedRect(QRectF(self.rect()).adjusted(.1,.1,-.1,-.1),11,11)
        p.setClipPath(mask)
        p.fillRect(self.rect(),self.color)
        px=self.picture.deviceIndependentSize()
        x=max(0,self.width()-px.width()) if self.edge=="left" else 0
        y=max(0,self.height()-px.height()) if self.edge=="top" else 0
        p.drawPixmap(QPointF(x,y),self.picture)
        p.end()

    def fade(self,done):
        effect=QGraphicsOpacityEffect(self)
        effect.setOpacity(1)
        self.setGraphicsEffect(effect)
        self.motion=QPropertyAnimation(effect,b"opacity",self)
        self.motion.setDuration(105)
        self.motion.setStartValue(1.0)
        self.motion.setEndValue(0.0)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.finished.connect(done)
        self.motion.start()

class DragController(QObject):
    """One press-to-drag gesture across noninteractive parts of a floating surface."""
    def __init__(self,panel):
        super().__init__(panel)
        self.panel=panel
        self.source=None
        self.anchor=self.origin=None
        self.motion=False
        self.grabbed=False
        self._old_cursor=None
        self.split_origin=None
        self.nodes=[]

    def bind(self,root):
        self.cancel(False)
        for old in self.nodes:
            try:old.removeEventFilter(self)
            except RuntimeError:pass # a previous canvas has already been destroyed
        node=[root,*root.findChildren(QWidget)]
        self.nodes=node
        for child in node:child.installEventFilter(self)

    @staticmethod
    def interactive(widget,stop):
        while widget is not None and widget is not stop:
            if isinstance(widget,(Seam,QAbstractButton,QComboBox,QScrollBar,QAbstractSpinBox,QAbstractItemView,QLineEdit,QTextEdit)):
                return True
            if (isinstance(widget,QLabel) and
                    widget.textInteractionFlags()&(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.LinksAccessibleByMouse)):
                return True
            widget=widget.parentWidget()
        return False

    def eventFilter(self,obj,event):
        pane=self.panel
        if not pane.floating or pane.owner.closing:return False
        k=event.type()
        if k==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape and self.anchor is not None:
            self.cancel();event.accept();return True
        if k in (QEvent.Type.WindowDeactivate,QEvent.Type.Hide) and obj is pane and self.anchor is not None:
            self.cancel()
        if k==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            if self.interactive(obj,pane):return False
            self.source=obj
            self.origin=pane.pos()
            point=event.globalPosition().toPoint()
            self.start=point
            self.anchor=point-self.origin
            self.motion=False
            if isinstance(obj,DragSurface):obj.setFocus(Qt.FocusReason.MouseFocusReason)
            event.accept();return True
        if k==QEvent.Type.MouseMove and self.anchor is not None and event.buttons()&Qt.MouseButton.LeftButton:
            point=event.globalPosition().toPoint()
            if not self.motion:
                if (point-self.start).manhattanLength()<QApplication.startDragDistance():return True
                self.motion=True
                self._old_cursor=pane.cursor()
                pane.setCursor(Qt.CursorShape.SizeAllCursor)
                if pane.isVisible() and QApplication.platformName()=="windows":
                    pane.grabMouse()
                    self.grabbed=True
            pane.float_move(point-self.anchor,point)
            if not self._just_split(point):pane.owner.preview(pane,point)
            if pane.handle:pane.handle.update()
            event.accept();return True
        if k==QEvent.Type.MouseButtonRelease and self.anchor is not None and event.button()==Qt.MouseButton.LeftButton:
            point=event.globalPosition().toPoint()
            moved=self.motion
            just_split=self._just_split(point)
            if moved:pane.float_move(point-self.anchor,point)
            self.clear()
            event.accept()
            if not moved:pane.owner.clear_target()
            elif just_split or not pane.owner.drop(pane,point):
                pane.place_widget(pane.pos(),screen_at(point,pane.screen()),True)
            return True
        return False

    def continue_pull(self,point):
        """Transfer the *held* gesture from the seam to the new window."""
        if not self.panel.floating or not self.panel.isVisible():return
        if not (QApplication.mouseButtons()&Qt.MouseButton.LeftButton):return
        self.source=self.panel;self.origin=self.panel.pos();self.start=QPoint(point)
        self.anchor=point-self.origin;self.motion=True
        self.split_origin=QPoint(point)
        self._old_cursor=self.panel.cursor()
        self.panel.setCursor(Qt.CursorShape.SizeAllCursor)
        self.panel.grabMouse()
        self.grabbed=(QWidget.mouseGrabber() is self.panel)
        if not self.grabbed:self.clear()

    def _just_split(self,point):
        return self.split_origin is not None and (point-self.split_origin).manhattanLength()<QApplication.startDragDistance()+5

    def clear(self):
        self.split_origin=None
        if self.grabbed and QWidget.mouseGrabber() is self.panel:
            self.panel.releaseMouse()
        self.grabbed=False
        self.source=self.origin=self.anchor=None
        self.motion=False
        if self._old_cursor is not None:
            self.panel.setCursor(self._old_cursor);self._old_cursor=None
        if self.panel.handle:self.panel.handle.update()

    def cancel(self,restore=True):
        if self.anchor is None:return False
        pane=self.panel
        if restore and self.motion:pane.place_widget(self.origin,screen_at(self.origin,pane.screen()),False)
        self.clear()
        pane.owner.clear_target()
        return True


def draw_join(widget,horizontal,theme,bright,pull,opacity,rail=False,at=None):
    """Thin etched join. Both light and silhouette taper before the ends."""
    if opacity<=0:return
    p=QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
    if not horizontal:p.translate(widget.width(),0);p.rotate(90)
    w,h=(widget.width(),widget.height()) if horizontal else (widget.height(),widget.width())
    dark=theme in ("dark","graphite")
    tone=QColor(("#83d8ff" if bright else "#86b4c5") if dark else ("#2189c6" if bright else "#588b9d"))
    def tint(alpha):
        c=QColor(tone);c.setAlphaF(max(0,min(1,alpha*opacity)));return c
    x=1.1 if rail else w*.5
    gap=min(12.,h*.08)
    span=h-2*gap
    if span<5:p.end();return
    y=gap+span*.5
    rx=min(8.2,max(2.,w*.52))*(1+.12*pull)
    p.save();p.translate(x,y);p.scale(rx,span*.5)
    mist=QRadialGradient(QPointF(0,0),1.)
    for u,v in ((0.,.42 if bright else .17),(.33,.25 if bright else .10),(.7,.075 if bright else .034),(1.,0.)):
        mist.setColorAt(u,tint(v))
    p.setPen(Qt.PenStyle.NoPen);p.setBrush(mist);p.drawEllipse(QRectF(-1.,-1.,2.,2.));p.restore()
    if rail and at is not None and bright:
        cy=max(gap+2,min(h-gap-2,at))
        p.save();p.translate(x,cy);p.scale(min(11.,w*.85),min(70.,span*.24))
        bloom=QRadialGradient(QPointF(0,0),1.)
        bloom.setColorAt(0.,tint(.54));bloom.setColorAt(.48,tint(.19));bloom.setColorAt(1.,tint(0))
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(bloom);p.drawEllipse(QRectF(-1.,-1.,2.,2.));p.restore()
    # One continuous lens, not a full-height stripe with blunt caps.
    half=(.92 if bright else .7)+.32*pull
    spine=QPainterPath();spine.moveTo(x,gap)
    spine.cubicTo(x+half,gap+span*.14,x+half,gap+span*.29,x+half,y)
    spine.cubicTo(x+half,gap+span*.71,x+half,gap+span*.86,x,h-gap)
    spine.cubicTo(x-half,gap+span*.86,x-half,gap+span*.71,x-half,y)
    spine.cubicTo(x-half,gap+span*.29,x-half,gap+span*.14,x,gap)
    spine.closeSubpath()
    grad=QLinearGradient(x,gap,x,h-gap)
    for u,v in ((0,0.),(.08,.32),(.22,.68),(.5,.97 if bright else .72),(.78,.68),(.92,.32),(1.,0.)):
        grad.setColorAt(u,tint(v))
    p.fillPath(spine,grad);p.end()


class JoinAfterglow(QWidget):
    """A decoration at the old join: never holds layout or intercepts a gesture."""
    def __init__(self,seam):
        panel=seam.panel
        super().__init__(panel.owner.window)
        self.setObjectName("ThermalJoinAfterglow")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.horizontal=seam.horizontal;self.theme=panel.owner.theme;self.level=1.
        # Use old join position before sync relays out the persistent CPU card.
        self.setGeometry(QRect(seam.mapTo(self.parentWidget(),QPoint()),seam.size()))
        self.motion=QVariantAnimation(self)
        self.motion.setDuration(170);self.motion.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.motion.setStartValue(1.);self.motion.setEndValue(0.)
        self.motion.valueChanged.connect(self.set_level);self.motion.finished.connect(self.retire)
        self.show();self.raise_();self.motion.start()
    def set_level(self,n):self.level=float(n);self.update()
    def retire(self):
        self.motion.stop();self.hide();self.deleteLater()
    def paintEvent(self,event):draw_join(self,self.horizontal,self.theme,True,0.,self.level)


class RailJoin(QWidget):
    """Content-side shoulder of the actual sidebar. Only appears for a sole CPU."""
    def __init__(self,panel):
        super().__init__(panel.owner.window)
        self.panel=panel;self.press=None;self.pending=False;self.heat=0.;self.at=None
        self.keyboard_focus=False;self.generation=0
        self.setObjectName("ThermalRailJoin")
        self.setMouseTracking(True);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setAccessibleName(panel.tr("Від’єднати процесор","Detach CPU panel"))
        self.setAccessibleDescription(panel.tr("Потягніть праворуч або натисніть Enter.","Pull right or press Enter."))
        self.fade=QVariantAnimation(self);self.fade.setDuration(105)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.valueChanged.connect(self._heat);self.hide()

    def ready(self):
        o=self.panel.owner
        return (not o.closing and not o.covered and o.active=="thermal" and o.current()=="thermal"
                and self.panel.isVisible() and self.panel.groups()==("cpu",) and o.side_edge is not None)

    def sync(self):
        if not self.ready():self.hide();return
        o=self.panel.owner;view=o.window.view
        origin=view.mapTo(o.window,QPoint())
        x=origin.x()+o.side_edge
        # The grab area never covers the sidebar itself or the native title bar.
        top=origin.y()+5;bottom=origin.y()+view.height()-5
        if bottom-top<35:self.hide();return
        self.setGeometry(x,top,12,bottom-top);self.show();self.raise_()

    def showEvent(self,e):
        super().showEvent(e);QApplication.instance().installEventFilter(self)
    def hideEvent(self,e):
        QApplication.instance().removeEventFilter(self)
        self.press=None;self.pending=False;self.fade.stop();self.heat=0.;self.at=None
        self.generation+=1;self.keyboard_focus=False
        super().hideEvent(e)
    def _heat(self,v):self.heat=float(v);self.update()
    def warmth(self,n):
        n=round(max(0.,min(1.,n)),2)
        if self.panel.owner.reduced:self.fade.stop();self._heat(n);return
        if self.fade.state()==self.fade.State.Running and self.fade.endValue()==n:return
        self.fade.stop()
        if abs(self.heat-n)<.012:self._heat(n);return
        self.fade.setStartValue(self.heat);self.fade.setEndValue(n);self.fade.start()
    def eventFilter(self,obj,e):
        # Observe only mouse moves on the owning Hub window, never consume them.
        if e.type()==QEvent.Type.MouseMove and self.press is None and isinstance(obj,QWidget):
            if obj.window() is self.window():
                q=self.mapFromGlobal(e.globalPosition().toPoint())
                self.at=q.y()
                self.warmth(1-abs(q.x()-1)/24 if 2<q.y()<self.height()-2 else 0)
            elif self.heat:self.warmth(0)
        elif e.type() in (QEvent.Type.WindowDeactivate,QEvent.Type.Leave) and obj is self.window():
            self.press=None;self.warmth(0)
        return False
    def focusInEvent(self,e):
        self.keyboard_focus=e.reason() in (Qt.FocusReason.TabFocusReason,Qt.FocusReason.BacktabFocusReason,Qt.FocusReason.ShortcutFocusReason)
        super().focusInEvent(e);self.update()
    def focusOutEvent(self,e):self.keyboard_focus=False;super().focusOutEvent(e);self.update()
    def paintEvent(self,e):
        val=1. if self.press is not None or self.keyboard_focus else self.heat
        draw_join(self,True,self.panel.owner.theme,True,0.,val,True,self.at)
    def mousePressEvent(self,e):
        if e.button()!=Qt.MouseButton.LeftButton or not self.ready() or self.pending:return super().mousePressEvent(e)
        self.press=e.globalPosition().toPoint();self.at=e.position().y();self.update();e.accept()
    def commit(self,point,held):
        if self.pending:return
        self.press=None;self.pending=True;generation=self.generation
        # Capture/focus do not switch until the original handler returns.
        def go():
            if generation!=self.generation:return
            self.pending=False
            if self.isVisible() and self.ready():self.panel.owner.detach("cpu",point,held=held)
        QTimer.singleShot(0,self,go)
    def check(self,e,held):
        d=e.globalPosition().toPoint()-self.press
        threshold=max(15,QApplication.startDragDistance()+3)
        if d.x()>=threshold and d.x()>abs(d.y()):self.commit(e.globalPosition().toPoint(),held)
        elif d.x()<=-threshold or abs(d.y())>=threshold and abs(d.y())>=abs(d.x()):self.press=None
        self.update();e.accept()
    def mouseMoveEvent(self,e):
        if self.press is None:return super().mouseMoveEvent(e)
        if not e.buttons()&Qt.MouseButton.LeftButton:self.press=None;self.update();return
        self.check(e,True)
    def mouseReleaseEvent(self,e):
        if self.press is None or e.button()!=Qt.MouseButton.LeftButton:return super().mouseReleaseEvent(e)
        self.check(e,False);self.press=None;self.update()
    def event(self,e):
        if e.type()==QEvent.Type.UngrabMouse and self.press is not None:
            self.press=None;self.update()
        return super().event(e)
    def keyPressEvent(self,e):
        if e.key()==Qt.Key.Key_Escape:self.press=None;self.update();e.accept();return
        if e.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and not e.isAutoRepeat() and self.ready():
            self.commit(None,False);e.accept();return
        super().keyPressEvent(e)


class Seam(QWidget):
    """The actual illuminated join, with elastic pull feedback and keyboard split."""
    def __init__(self,panel,horizontal=True):
        super().__init__()
        self.panel=panel
        self.horizontal=horizontal
        self.press=None
        self.delta=0
        self.setObjectName("ThermalSeam")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(panel.tr("Стик CPU та GPU","CPU and GPU seam"))
        self.setAccessibleDescription(panel.tr("Потягніть убік або натисніть Enter, щоб роз’єднати.","Pull the join or press Enter to separate."))
        self.orient(horizontal)

    def orient(self,horizontal):
        self.horizontal=horizontal
        self.setMinimumSize(0,0)
        self.setMaximumSize(16777215,16777215)
        if horizontal:
            self.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Expanding)
            self.setFixedWidth(10)
        else:
            self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            self.setFixedHeight(8)
        self.setCursor(Qt.CursorShape.SplitHCursor if horizontal else Qt.CursorShape.SplitVCursor)
        self.update()

    def enterEvent(self,event):
        self.update();super().enterEvent(event)
    def leaveEvent(self,event):
        self.update();super().leaveEvent(event)
    def focusInEvent(self,event):
        self.update();super().focusInEvent(event)
    def focusOutEvent(self,event):
        self.update();super().focusOutEvent(event)

    def paintEvent(self,event):
        draw_join(self,self.horizontal,self.panel.owner.theme,
                  self.underMouse() or self.press is not None or self.hasFocus(),
                  min(1,abs(self.delta)/40),1.0)

    def _pull(self,value):
        self.delta=value
        size=(10 if self.horizontal else 8)+min(21,round(abs(value)*.42))
        (self.setFixedWidth if self.horizontal else self.setFixedHeight)(size)
        self.update()

    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton:return super().mousePressEvent(event)
        self.press=event.globalPosition().toPoint()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.update();event.accept()

    def mouseMoveEvent(self,event):
        if self.press is None:return super().mouseMoveEvent(event)
        off=event.globalPosition().toPoint()-self.press
        val=off.x() if self.horizontal else off.y()
        if abs(val)>=max(15,QApplication.startDragDistance()+3):
            at=event.globalPosition().toPoint()
            self.press=None;self._pull(0)
            self._finish(1 if val>0 else -1,at,held=True)
        else:self._pull(val)
        event.accept()

    def mouseReleaseEvent(self,event):
        if self.press is None or event.button()!=Qt.MouseButton.LeftButton:return super().mouseReleaseEvent(event)
        stop=event.globalPosition().toPoint()
        off=stop-self.press
        value=off.x() if self.horizontal else off.y()
        self.press=None
        self._pull(0)
        if abs(value)>=max(15,QApplication.startDragDistance()+3):
            self._finish(1 if value>0 else -1,stop)
        event.accept()

    def event(self,e):
        if e.type() in (QEvent.Type.Hide,QEvent.Type.UngrabMouse,QEvent.Type.WindowDeactivate) and self.press is not None:
            self.press=None;self._pull(0)
        return super().event(e)

    def _finish(self,direction=1,point=None,held=False):
        panel=self.panel
        if panel.floating and panel.key=="bundle":
            axis=self.horizontal
            QTimer.singleShot(0,lambda:panel.owner.split_bundle(direction,point,axis,held) if panel.key=="bundle" else None)
        elif panel.key=="thermal":
            keys=panel.groups()
            if not keys:return
            moving=keys[-1] if direction>0 else keys[0]
            QTimer.singleShot(0,lambda:panel.owner.detach(moving,point,held=held))

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape and self.press is not None:
            self.press=None;self._pull(0);event.accept();return
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space) and not event.isAutoRepeat():
            self._finish(-1 if event.modifiers()&Qt.KeyboardModifier.ShiftModifier else 1)
            event.accept();return
        super().keyPressEvent(event)

class DragSurface(QWidget):
    """Visible hint and keyboard handle; dragging also works elsewhere on a floating pane."""
    def __init__(self,panel,dots=True,split=None):
        super().__init__()
        self.panel=panel
        self.dots=dots
        self.setObjectName("MoveThermal")
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(18)
        if dots:self.setFixedHeight(24)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setAccessibleName(panel.tr("Перемістити панель","Move panel"))
        self.setToolTip(panel.tr("Перетягніть або натисніть стрілки.","Drag or use the arrow keys.")
                        +(panel.tr(" Ctrl+Shift+Enter — роз’єднати."," Ctrl+Shift+Enter separates.") if panel.key=="bundle" else ""))

    @property
    def anchor(self):
        return self.panel.dragger.anchor

    def paintEvent(self,event):
        if not self.dots:return
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        dark=self.panel.owner.theme in ("dark","graphite")
        active=self.underMouse() or self.panel.dragger.motion or self.hasFocus()
        tone=QColor(("#d2e7eb" if active else "#89939a") if dark else ("#131c26" if active else "#536273"))
        bg=QColor(tone);bg.setAlpha(19 if active else 0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1,2,-1,-2),7,7)
        p.setBrush(tone)
        for dy in (-2.2,2.2):
            for j in (-2,-1,0,1,2):
                p.drawEllipse(QPointF(self.width()*.5+j*4.7,self.height()*.5+dy),1.1,1.1)
        p.end()

    def keyPressEvent(self,e):
        key,mod=e.key(),e.modifiers()
        enter=key in (Qt.Key.Key_Return,Qt.Key.Key_Enter)
        if e.isAutoRepeat() and (enter or key==Qt.Key.Key_Escape):
            e.accept();return
        if key==Qt.Key.Key_Escape and self.panel.dragger.cancel():
            e.accept();return
        if enter and mod&Qt.KeyboardModifier.ControlModifier:
            if mod&Qt.KeyboardModifier.ShiftModifier:self.panel.owner.keyboard_join_split(self.panel)
            else:self.panel.owner.dock(self.panel.key)
            e.accept();return
        moves={Qt.Key.Key_Left:(-1,0),Qt.Key.Key_Right:(1,0),Qt.Key.Key_Up:(0,-1),Qt.Key.Key_Down:(0,1)}
        if key in moves and self.panel.floating:
            dx,dy=moves[key]
            screen=self.panel.screen()
            pitch=icon_grid(screen) if self.panel.glance else QPoint(22,22)
            self.panel.place_widget(self.panel.pos()+QPoint(dx*pitch.x(),dy*pitch.y()),screen,self.panel.glance)
            e.accept();return
        if self.panel.glance and (key==Qt.Key.Key_Escape or (enter and mod==Qt.KeyboardModifier.NoModifier)):
            self.panel.toggle_glance()
            e.accept();return
        super().keyPressEvent(e)
