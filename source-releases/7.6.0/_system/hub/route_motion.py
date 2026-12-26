"""Bounded content-only reveal for the docked Qt pages. Never touches an
app window, a web surface, scroll geometry, provider state, or navigation."""
from PySide6.QtCore import QEvent, QObject, QRectF, QTimer, QVariantAnimation, QEasingCurve, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPalette
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QApplication,QGraphicsEffect,QWidget,QAbstractScrollArea

LIMIT=7
STEP=38
DURATION=315
_ABORT={QEvent.Type.KeyPress,QEvent.Type.MouseButtonPress,QEvent.Type.Wheel,
        QEvent.Type.TouchBegin,QEvent.Type.TabletPress}

def layout_nodes(layout):
    if layout is None:return []
    children=[]
    for i in range(layout.count()):
        item=layout.itemAt(i)
        if item.widget() is not None:children.append(item.widget())
        elif item.layout() is not None:children.extend(layout_nodes(item.layout()))
    return children

def route_groups(canvas):
    """Unwrap a centering layout; stop at real cards/rows, never the canvas."""
    if canvas is None:return []
    nodes=layout_nodes(canvas.layout())
    for _ in range(2):
        if len(nodes)!=1 or nodes[0].layout() is None:break
        children=layout_nodes(nodes[0].layout())
        if not children:break
        nodes=children
    return nodes

class _Reveal(QGraphicsEffect):
    def __init__(self,parent):
        super().__init__(parent)
        self.alpha=.57;self.lift=7.0
    def boundingRectFor(self,rect):
        # Constant paint allowance, not widget/layout movement.
        return QRectF(rect).adjusted(0,0,0,8)
    def draw(self,painter):
        painter.save()
        try:
            painter.setOpacity(painter.opacity()*self.alpha)
            painter.translate(0,self.lift)
            self.drawSource(painter)
        finally:painter.restore()

# Native counterpart to Home's hubDock/hubLeanIn/hubTypeIn: same four stops, easing
# and finish. QPainter only; never shift children, resize windows, or overlay a hit target.
def _curve(a,b,c,d):
    cv=QEasingCurve(QEasingCurve.Type.BezierSpline)
    cv.addCubicBezierSegment(QPointF(a,b),QPointF(c,d),QPointF(1,1));return cv
_DOCK=_curve(.24,.57,.33,1);_TYPE=_curve(.2,.6,.28,1)
def _between(stops,x,curve):
    for (t,a),(z,b) in zip(stops,stops[1:]):
        if x<=z:
            f=curve.valueForProgress(max(0.,min(1.,(x-t)/(z-t))))
            return a+(b-a)*f
    return stops[-1][1]
class _HomeReveal(QGraphicsEffect):
    def __init__(self,widget,idx,light,color):
        super().__init__(widget);self.lead=isinstance(widget,QLabel) or widget.objectName()=="tgDeskHead"
        self.light=light;self.color=QColor(color);self.i=idx;self.ms=0.
        self.name="hubLeanIn" if self.lead else "hubDock"
        self.delay=25 if self.lead else min(230,92+idx*37)
        self.dur=475 if self.lead else 825
    def boundingRectFor(self,rect):
        # Clip to page, not to the original child, but never allocate a whole-window blur buffer.
        return QRectF(rect).adjusted(-min(72,rect.width()*.14),-55,min(72,rect.width()*.14),68)
    def draw(self,p):
        r=self.sourceBoundingRect(Qt.CoordinateSystem.LogicalCoordinates)
        if r.isEmpty():return
        t=max(0.,min(1.,(self.ms-self.delay)/self.dur));x=0.
        if self.lead:
            alpha=_between(((0,0),(.68,1),(1,1)),t,_TYPE)
            y=_between(((0,-min(45.,r.height()*.7)),(.68,1.4),(1,0)),t,_TYPE)
            sx=sy=_between(((0,1.115),(.68,1.),(1,1.)),t,_TYPE)
        else:
            alpha=_between(((0,0),(.18,.76),(.64,1),(1,1)),t,_DOCK)
            y=_between(((0,min(52,r.height()*.19+8)),(.64,4),(.83,-1),(1,0)),t,_DOCK)
            x=_between(((0,0 if self.i<2 else (1 if self.i%2==0 else -1)*min(27,r.width()*.047)),(.64,0),(1,0)),t,_DOCK)
            sx=_between(((0,1.26),(.64,.991),(.83,1.002),(1,1)),t,_DOCK)
            sy=_between(((0,1.26),(.64,.982),(.83,1.004),(1,1)),t,_DOCK)
        p.save()
        try:
            p.setOpacity(p.opacity()*alpha);c=r.center()
            p.translate(c.x()+x,c.y()+y);p.scale(sx,sy);p.translate(-c)
            # Draw the short travelling arc first. drawSource() may switch the Qt
            # backing-store painter; never add new paint operations after delegating.
            m=self.ms-225
            if self.light and 0<m<840:
                u=m/840.;strength=min(m/155.,1.)*min((840-m)/280.,1.)
                ring=QPainterPath();ring.addRoundedRect(r.adjusted(-1,-1,1,1),14,14)
                phase=(.30+.99*(u*u*(3-2*u)))%1.
                p.save();p.setRenderHint(QPainter.RenderHint.Antialiasing)
                for n in range(-7,8):
                    col=QColor(self.color);col.setAlphaF(min(1.,strength*(1-abs(n)/8)*.94))
                    pen=QPen(col);pen.setWidthF(1.65);pen.setCapStyle(Qt.RoundCap);p.setPen(pen)
                    k=(phase+n*.012)%1.;z=(k+.012)%1.
                    # The closed path abuts at 0/1; don't draw a chord across a corner.
                    if z>k:p.drawLine(ring.pointAtPercent(k),ring.pointAtPercent(z))
                p.restore()
            self.drawSource(p)
        finally:p.restore()

def _home_kind(panel):
    return type(panel).__module__ in {"telegram_mod.production","desktop_apps.panels","ember.panels"} and not getattr(panel,"floating",False)
def _high_contrast():
    try:return QApplication.styleHints().contrastPreference()==Qt.ContrastPreference.HighContrast
    except (RuntimeError,AttributeError):return False

class _RouteEntry(QObject):
    def __init__(self,panel):
        super().__init__(panel);self.panel=panel
        self.key=None;self.serial=0;self.effects=[];self.pending=None;self.filtering=False
        self.home=_home_kind(panel);self.begin=QTimer(self);self.begin.setSingleShot(True);self.begin.timeout.connect(self._play)
        self.clock=QVariantAnimation(self)
        self.clock.valueChanged.connect(self._frame);self.clock.finished.connect(self.clear)
    def request(self,key,targets,reduced):
        if key==self.key:
            if reduced:self.clear()
            return
        self.clear();self.key=key
        if reduced or (self.home and (_high_contrast() or (getattr(self.panel,"_signal",{}) or {}).get("forced",False))):return
        self.pending=targets;self.begin.start(0)
    def clear(self):
        self.begin.stop();self.pending=None;self.clock.stop()
        app=QApplication.instance()
        if self.filtering and app:app.removeEventFilter(self)
        self.filtering=False
        for widget,fx in self.effects:
            try:
                if widget.graphicsEffect() is fx:widget.setGraphicsEffect(None)
            except RuntimeError:pass
        self.effects=[]
    def _play(self):
        callback=self.pending;self.pending=None
        if callback is None or not self.panel.isVisible():return
        # Bound work to visible logical groups; never animate an entire scroll surface.
        pinned=False
        for widget in callback():
            if len(self.effects)>=LIMIT:break
            if not isinstance(widget,QWidget) or widget.isWindow() or isinstance(widget,QAbstractScrollArea):continue
            if not self.panel.isAncestorOf(widget) or not widget.isVisible() or widget.graphicsEffect():continue
            if widget.width()<12 or widget.height()<12:continue
            if any(a is widget or a.isAncestorOf(widget) or widget.isAncestorOf(a) for a,_ in self.effects):continue
            a=widget.mapTo(self.panel,widget.rect().topLeft())
            if a.y()>=self.panel.height() or a.y()+widget.height()<=0:continue
            if self.home:
                marked=not (isinstance(widget,QLabel) or widget.objectName()=="tgDeskHead")
                color=(getattr(self.panel,"_signal",{}) or {}).get("mark") or widget.palette().color(QPalette.Highlight)
                fx=_HomeReveal(widget,len(self.effects),marked and not pinned,color)
                pinned |= marked
            else:fx=_Reveal(widget)
            widget.setGraphicsEffect(fx)
            self.effects.append((widget,fx))
        if not self.effects:return
        self.serial+=1
        t=(max(1065,max(f.delay+f.dur for _,f in self.effects)) if self.home else DURATION+(len(self.effects)-1)*STEP)
        self.clock.setDuration(t);self.clock.setStartValue(0.0);self.clock.setEndValue(float(t))
        QApplication.instance().installEventFilter(self);self.filtering=True
        self.clock.start()
    def _frame(self,t):
        for i,(_,fx) in enumerate(self.effects):
            try:
                if self.home:
                    fx.ms=float(t);fx.update();continue
                x=max(0.0,min(1.0,(float(t)-i*STEP)/DURATION))
                eased=1-(1-x)**3
                fx.alpha=.57+.43*eased;fx.lift=7*(1-eased);fx.update()
            except RuntimeError:pass
    def eventFilter(self,obj,event):
        typ=event.type()
        if typ in _ABORT and isinstance(obj,QWidget) and obj.window() is self.panel.window():
            self.clear()
        elif typ==QEvent.Type.Hide and obj in (self.panel,self.panel.window()):
            self.clear()
        return False

def reveal_route(panel,key,targets,reduced=False):
    entry=getattr(panel,"_route_entry",None)
    if entry is None:entry=panel._route_entry=_RouteEntry(panel)
    reduced=bool(reduced or getattr(panel.window(),"_motion",True) is False)
    entry.request(key,targets,reduced)

def reset_route(panel):
    if panel is None:return
    entry=getattr(panel,"_route_entry",None)
    if entry:entry.clear();entry.key=None
