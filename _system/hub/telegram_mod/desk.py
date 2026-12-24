"""Presentation-only widgets for the native Telegram workspace."""
from datetime import datetime
from math import isfinite
from PySide6.QtCore import QEasingCurve,QPropertyAnimation,QRect,Qt,Signal
from PySide6.QtGui import QColor,QPainter,QPen,QShortcut,QKeySequence
from PySide6.QtWidgets import QFrame,QHBoxLayout,QLabel,QPushButton,QScrollArea,QSizePolicy,QVBoxLayout,QWidget

class Mark(QWidget):
    """Small outline icon backed by painter geometry, not a font glyph or emoji."""
    def __init__(self,kind="event",compact=False):
        super().__init__();self.kind=kind;self.setFixedSize(26 if compact else 30,26 if compact else 30)
        self.setAttribute(Qt.WA_TransparentForMouseEvents,True)
    def paintEvent(self,event):
        from .panel_style import palette
        host=self.parentWidget()
        while host and host.objectName()!="tgPanel":host=host.parentWidget()
        theme=host.state[2] if host is not None and host.state else "graphite"
        _,surface,_,ink,edge,_,_,_,_,soft,_,_=palette(theme)
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(soft));p.setPen(QPen(QColor(edge),1));p.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),8,8)
        p.translate(self.width()/2,self.height()/2)
        pen=QPen(QColor(ink),1.4);pen.setCapStyle(Qt.RoundCap);pen.setJoinStyle(Qt.RoundJoin);p.setPen(pen);p.setBrush(Qt.NoBrush)
        if self.kind=="bot":
            p.drawLine(-7,0,7,-6);p.drawLine(7,-6,3,7);p.drawLine(3,7,-1,2);p.drawLine(-1,2,-4,4)
            p.drawLine(-4,4,-3,-1);p.drawLine(-3,-1,3,-4);p.drawLine(-3,-1,-7,0)
        elif self.kind=="pair":
            p.drawRoundedRect(-7,-3,8,6,2.8,2.8);p.drawRoundedRect(-1,-3,8,6,2.8,2.8)
        elif self.kind=="check":
            p.drawLine(-5,0,-1,4);p.drawLine(-1,4,6,-4)
        else:
            p.drawEllipse(-6,-6,12,12);p.drawLine(0,-3,0,1);p.drawLine(0,1,3,3)
        p.end()

def plain(text,role="",wrap=False):
    label=QLabel(str(text));label.setTextFormat(Qt.PlainText);label.setWordWrap(wrap)
    if role:label.setProperty("tgRole",role)
    if wrap:label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum)
    return label

# Only known display labels are returned. Drop chat/message/author IDs and unknown data entirely.
def clean_events(events,labels,limit):
    if not isinstance(events,(tuple,list)):return ()
    chosen=[]
    for item in events[:100]:
        if not isinstance(item,(tuple,list)) or len(item)!=3:continue
        ts,code,_ignored=item
        if type(ts) not in (int,float) or not isfinite(ts) or not isinstance(code,str) or code not in labels:continue
        if code=="off":continue  # Service's initial sentinel is not a moderation event.
        try:stamp=datetime.fromtimestamp(ts).strftime("%H:%M")
        except (ValueError,OverflowError,OSError):continue
        chosen.append((stamp,labels[code]))
        if len(chosen)>=limit:break
    return tuple(chosen)

class EventRows(QWidget):
    def __init__(self,translate,limit=3):
        super().__init__();self.limit=limit;self.snapshot=None;self.t=translate
        self.setObjectName("tgEvents")
        self.rows=QVBoxLayout(self);self.rows.setContentsMargins(0,0,0,0);self.rows.setSpacing(0)
    def update_events(self,events,labels):
        itemlist=clean_events(events,labels,self.limit)
        if self.snapshot==itemlist:return
        self.snapshot=itemlist
        while (item:=self.rows.takeAt(0)) is not None:
            item.widget().hide();item.widget().deleteLater()
        if not itemlist:
            note=plain(self.t("Подій ще немає.","No events yet."),"muted",True)
            note.setContentsMargins(10,8,10,10);self.rows.addWidget(note);return
        for stamp,label in itemlist:
            r=QWidget();r.setObjectName("tgEventRow");r.setMinimumHeight(51)
            layout=QHBoxLayout(r);layout.setContentsMargins(10,8,10,8);layout.setSpacing(10)
            layout.addWidget(plain(stamp,"time"),0)
            point=QLabel("●");point.setTextFormat(Qt.PlainText)
            point.setProperty("tgRole","eventPoint");point.setAccessibleName("")
            code=next((k for k,v in labels.items() if v==label),"")
            point.setProperty("tone","danger" if code in ("deleted","not-deleted") else "warn" if code in ("review","would-delete","kept-error") else "ok" if code in ("allow","paired","running") else "muted")
            layout.addWidget(point,0);layout.addWidget(plain(label,"entry",True),1)
            self.rows.addWidget(r)

class Drawer(QWidget):
    """Child of the opaque native panel; no second desktop window is created."""
    dismiss=Signal()
    def __init__(self,host,title,tag,close_label,reduced=False):
        super().__init__(host);self.setObjectName("tgDrawer");self.reduced=reduced;self.anim=None
        self.shade=QPushButton(self);self.shade.setObjectName("tgShade");self.shade.setFocusPolicy(Qt.NoFocus)
        self.shade.setAccessibleName(close_label);self.shade.clicked.connect(self.dismiss)
        self.sheet=QFrame(self);self.sheet.setObjectName("tgSheet");self.sheet.setAccessibleName(title)
        wrapper=QVBoxLayout(self.sheet);wrapper.setContentsMargins(0,0,0,0);wrapper.setSpacing(0)
        header=QWidget();top=QHBoxLayout(header);top.setContentsMargins(16,6,10,6);top.setSpacing(4)
        top.addWidget(plain(tag,"caption"),1)
        self.closeButton=QPushButton("×");self.closeButton.setObjectName("tgDrawerClose");self.closeButton.setAccessibleName(close_label);self.closeButton.setFixedSize(34,34)
        self.closeButton.clicked.connect(self.dismiss);top.addWidget(self.closeButton)
        wrapper.addWidget(header)
        scroll=QScrollArea();scroll.setObjectName("tgDrawerScroll");scroll.setFrameShape(QFrame.NoFrame);scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);wrapper.addWidget(scroll)
        body=QWidget();body.setObjectName("tgDrawerBody")
        self.body=QVBoxLayout(body);self.body.setContentsMargins(18,10,18,18);self.body.setSpacing(12)
        self.body.addWidget(plain(title,"drawerTitle",True))
        scroll.setWidget(body)
        self.escape=QShortcut(QKeySequence(Qt.Key_Escape),self);self.escape.setContext(Qt.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self.dismiss)
    def frame(self):
        w=min(446,self.width())
        return QRect(self.width()-w,0,w,self.height())
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.anim is not None:self.anim.stop();self.anim=None
        self.shade.setGeometry(self.rect());self.sheet.setGeometry(self.frame())
    def motion(self):
        end=self.frame()
        if self.reduced:self.sheet.setGeometry(end)
        else:
            start=end.translated(12,0)
            animate=QPropertyAnimation(self.sheet,b"geometry",self);animate.setDuration(190)
            animate.setEasingCurve(QEasingCurve.OutCubic);animate.setStartValue(start);animate.setEndValue(end)
            self.anim=animate;animate.start()
        self.closeButton.setFocus(Qt.OtherFocusReason)

# Read-only Signal plot: 12 fixed 5-minute buckets from known local terminal outcomes.
# No event text or chat ID is retained. Counters are explicitly scoped to the bounded journal.
from PySide6.QtCore import QPointF
from PySide6.QtGui import QPainterPath,QLinearGradient
FINAL=frozenset(("allow","review","would-delete","deleted","not-deleted"))
def chart_data(events,now):
    buckets=[0]*12;counts=[0,0,0]
    if type(now) not in (float,int) or not isfinite(now) or not isinstance(events,(list,tuple)):return tuple(buckets),tuple(counts)
    for row in events[:100]:
        if not isinstance(row,(tuple,list)) or len(row)!=3:continue
        ts,code,_=row
        if type(ts) not in (float,int) or not isfinite(ts) or ts>now or type(code) is not str or code not in FINAL:continue
        counts[0]+=1;counts[1]+=int(code=="deleted");counts[2]+=int(code=="review")
        age=int(now-ts)//300
        if age<12:buckets[11-age]+=1
    return tuple(buckets),tuple(counts)

class Trace(QWidget):
    def __init__(self,host):
        super().__init__();self.host=host;self.values=();self.setObjectName("tgSignalTrace")
        self.setMinimumHeight(40);self.setMaximumHeight(62);self.setMinimumWidth(75)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
    def set_values(self,values):
        if self.values!=values:self.values=values;self.update()
    def paintEvent(self,event):
        t=self.host._signal;v=self.values
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        h=self.height()-5;w=self.width()-4
        p.setPen(QPen(QColor(t["line"]),1));p.drawLine(2,h,w+2,h)
        if v and max(v)>0:
            maximum=max(v);path=QPainterPath();pts=[QPointF(2+i*w/(len(v)-1),h-(h-5)*n/maximum) for i,n in enumerate(v)]
            path.moveTo(pts[0])
            for a,b in zip(pts,pts[1:]):
                x=(a.x()+b.x())/2;path.cubicTo(QPointF(x,a.y()),QPointF(x,b.y()),b)
            area=QPainterPath(path);area.lineTo(pts[-1].x(),h);area.lineTo(2,h);area.closeSubpath()
            if not t["forced"]:
                grad=QLinearGradient(0,0,0,h);c=QColor(t["chart"]);c.setAlpha(82);grad.setColorAt(0,c);c.setAlpha(0);grad.setColorAt(1,c)
                p.fillPath(area,grad)
            p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor(t["chart"]),2));p.drawPath(path)
        p.end()
