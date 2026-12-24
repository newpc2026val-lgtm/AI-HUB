"""Native, keyboard-accessible surfaces. No hooks; only explicit, scoped hotkey registration in display.py."""
from __future__ import annotations
import math, time, json
from PySide6.QtCore import Qt,QTimer,QPoint,QPointF,QRectF,QRect,QSize,Signal,QPropertyAnimation,QEasingCurve
from PySide6.QtGui import QColor,QPainter,QPen,QBrush,QFont,QLinearGradient,QRadialGradient,QShortcut,QKeySequence,QPainterPath
from PySide6.QtWidgets import (QApplication,QLabel,QFrame,QHBoxLayout,QVBoxLayout,QWidget,QDialog,QPushButton,QLineEdit,
                                QComboBox,QSizePolicy,QGraphicsOpacityEffect,QScrollArea,QPlainTextEdit)
from .engine import MODELS

def theme(dark):
    bg,layer,text,sub,border,field,hover,primary,on=(
       ('#1a1b1e','#222428','#f3f5f8','#abb4c4','#333640','#1d1f23','#30343c','#e8edfa','#162035') if dark else
       ('#ffffff','#ffffff','#16191f','#636c7b','#e2e5eb','#f6f7fa','#edf1f7','#20252e','#ffffff'))
    return f"""
QWidget#Compass, QScrollArea#Panes, QWidget#Stage {{background:{bg};border:0;}}
QWidget#Compass, QWidget#Stage, QDialog#Prompt, QDialog#Keys {{color:{text};font:10pt 'Segoe UI';}}
QDialog#Keys {{ background:{bg}; }}
QFrame#Card {{background:{layer};border:1px solid {border};border-radius:18px;}}
QFrame#Banner {{background:{field};border-radius:14px;}}
QLabel {{color:{text};background:transparent;border:0;font:10pt 'Segoe UI';}}
QLabel#title {{font:600 19pt 'Segoe UI';}}
QLabel#headline {{font:600 13pt 'Segoe UI';}}
QLabel#quiet {{color:{sub};font:9.5pt 'Segoe UI';}}
QLabel#kicker {{color:{sub};font:600 9pt 'Segoe UI';}}
QLabel#value {{font:600 24pt 'Segoe UI';}}
QLabel#signal {{color:{'#82c9fd' if dark else '#2356ba'};font:600 10pt 'Segoe UI';}}
QLineEdit,QPlainTextEdit,QComboBox,QListWidget {{background:{field};color:{text};border:1px solid {border};padding:8px 11px;border-radius:11px;selection-background-color:#226db8;selection-color:white;font:10pt 'Segoe UI';}}
QLineEdit#task {{font:12pt 'Segoe UI';padding:13px 14px;}}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus {{border-color:#5e8dc7;}}
QListWidget::item{{padding:7px 8px;border-radius:7px;}}
QListWidget::item:selected{{background:{hover};color:{text};}}
QComboBox {{padding-right:28px;}}
QComboBox::drop-down {{background:transparent;border:none;subcontrol-origin:padding;subcontrol-position:top right;width:28px;}}
QComboBox QAbstractItemView {{background:{layer};color:{text};padding:6px;selection-background-color:#226db8;selection-color:white;border:1px solid {border};}}
QPushButton {{font:600 10pt 'Segoe UI';background:{field};color:{text};border:1px solid {border};border-radius:10px;padding:8px 13px;min-height:17px;}}
QPushButton:hover {{background:{hover};}}
QPushButton:focus {{border:1px solid #3288d0;}}
QPushButton:disabled {{color:{sub};}}
QPushButton#primary {{background:{primary};color:{on};border:1px solid {primary};}}
QPushButton#primary:hover {{background:{'#c3daf9' if dark else '#374862'};}}
QPushButton#primary:disabled {{background:{field};color:{sub};border-color:{border};}}
QPushButton#link {{background:transparent;color:{'#87c2ff' if dark else '#2555af'};border:none;padding:4px;}}
QPushButton#primary {{background:{'#76dace' if dark else '#144f95'};color:{'#112c37' if dark else '#ffffff'};border:1px solid transparent;padding:9px 15px;}}
QPushButton#primary:hover {{background:{'#a4f0e7' if dark else '#236bb3'};}}
QPushButton#primary:disabled {{background:{field};color:{sub};border-color:{border};}}
QPushButton#link:hover {{background:{hover};}}
QListWidget {{padding:6px;}}
QPushButton#chip {{padding:6px 12px;min-height:17px;border-radius:14px;background:{field};font:9pt 'Segoe UI';}}
QPushButton#chip:hover {{background:{hover};}}
QLabel#signal {{font:600 10pt 'Segoe UI';color:{'#7de5cd' if dark else '#126f77'};}}
QScrollBar:vertical {{background:transparent;width:0;}}
QScrollBar::handle:vertical {{background:{border};border-radius:3px;}}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
"""

def label(text,kind='',wrap=True):
    q=QLabel();q.setTextFormat(Qt.PlainText);q.setText(str(text));q.setObjectName(kind);q.setWordWrap(wrap)
    if wrap:q.setMinimumWidth(0);q.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
    return q

def btn(title,proc=None,role=''):
    b=QPushButton(title);b.setAccessibleName(title);b.setObjectName(role);b.setAutoDefault(False);b.setCursor(Qt.PointingHandCursor)
    if proc:b.clicked.connect(lambda checked=False:proc())
    return b

def lay(obj=None,vertical=True,gap=12,pad=0):
    q=(QVBoxLayout if vertical else QHBoxLayout)(obj);q.setContentsMargins(pad,pad,pad,pad);q.setSpacing(gap);return q

def row(*items):
    v=lay(None,False,9)
    for item in items:
        if isinstance(item,tuple):v.addWidget(*item)
        elif item is None:v.addStretch()
        else:v.addWidget(item)
    return v

def card(layout,pad=22):
    obj=QFrame();obj.setObjectName('Card')
    layout.addWidget(obj)
    return lay(obj,pad=pad)

class Graph(QWidget):
    selected=Signal(str)
    def __init__(self):
        super().__init__();self.setMinimumHeight(258);self.setMouseTracking(True);self.setMinimumWidth(92)
        self.labels=[];self.links=[];self.active='';self.points={};self.hot='';self.setAccessibleName('Markdown')
        self.dark=False;self.motion=True;self.origins={};self.begin=0.
        self.ease=QTimer(self);self.ease.setInterval(17);self.ease.timeout.connect(self.advance)
    def advance(self):
        if time.monotonic()-self.begin>=.4:self.ease.stop()
        self.update()
    def hideEvent(self,e):self.ease.stop()
    def set(self,notes,edges,active,dark):
        degree={n.title:0 for n in notes}
        for a,b in edges:degree[a]+=1;degree[b]+=1
        near={x for edge in edges if active in edge for x in edge}
        labels=sorted(degree,key=lambda a:(a!=active,a not in near,-degree[a],a))[:32]
        if labels!=self.labels and self.motion and self.isVisible() and self.points:
            self.origins=self.points.copy();self.begin=time.monotonic();self.ease.start()
        self.labels=labels
        self.active=active;self.links=edges;self.dark=dark;self.update()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        w=self.width();h=self.height();c=QPointF(w*.5,h*.5)
        p.setPen(Qt.NoPen);p.setBrush(QColor('#252931' if self.dark else '#f6f8fc'));p.drawRoundedRect(QRectF(self.rect()),14,14)
        p.setBrush(QColor('#3a4352' if self.dark else '#dae1ef'))
        for x in range(13,w-8,18):
            for y in range(13,h-8,18):p.drawEllipse(QPointF(x,y),.85,.85)
        self.points={}
        count=len(self.labels)
        if count==0:
            for i in (29,52,79):
                p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor(110,150,220,60),1));p.drawEllipse(c,i,i)
            p.setBrush(QColor('#658af4'));p.setPen(Qt.NoPen);p.drawEllipse(c,8,8)
            p.end();return
        for i,name in enumerate(self.labels):
            if count==2:pt=QPointF(w*(.27+.46*i),c.y())
            elif count==3:pt=QPointF(w*(.50,.23,.77)[i],h*(.26,.68,.68)[i])
            elif i==0:pt=c
            else:
                ring=(i-1)//9+1
                amount=min(count-1-(ring-1)*9,9)
                angle=-math.pi*.5+2*math.pi*(i-1)/max(amount,1)+ring*.21
                r=(.25+.175*ring) if count>10 else .87
                pt=QPointF(c.x()+max(0,w/2-48)*r*math.cos(angle),c.y()+max(0,h/2-34)*r*math.sin(angle))
            if self.ease.isActive() and name in self.origins:
                origin=self.origins[name];f=min(1.,(time.monotonic()-self.begin)/.4)
                pt=origin+(pt-origin)*(1-(1-f)**4)
            self.points[name]=pt
        for a,b in self.links:
            if a in self.points and b in self.points:
                hot=self.hot in (a,b) or self.active in (a,b)
                p.setPen(QPen(QColor(90,145,225,165 if hot else 82),1.7 if hot else 1));p.drawLine(self.points[a],self.points[b])
        for k,pt in self.points.items():
            focus=k in (self.hot,self.active)
            if focus:
                p.setPen(Qt.NoPen);p.setBrush(QColor(95,141,244,48));p.drawEllipse(pt,14,14)
            p.setBrush(QColor('#4e85ed' if focus else '#45b4ae'));p.setPen(Qt.NoPen);p.drawEllipse(pt,7 if focus else 5,7 if focus else 5)
            if count<=9 or focus:
                p.setPen(QColor('#ebeff9' if self.dark else '#34435a'))
                p.drawText(QRectF(pt.x()-48,pt.y()+10,96,19),Qt.AlignCenter,p.fontMetrics().elidedText(k,Qt.ElideRight,92))
        p.end()
    def hit(self,p):
        return next((k for k,v in self.points.items() if (p-v).manhattanLength()<21),'')
    def mouseMoveEvent(self,event):
        self.hot=self.hit(event.position());self.setCursor(Qt.PointingHandCursor if self.hot else Qt.ArrowCursor)
        self.setToolTip(self.hot);self.update()
    def mousePressEvent(self,event):
        name=self.hit(event.position())
        if name and event.button()==Qt.LeftButton:self.selected.emit(name)
    def leaveEvent(self,event):self.hot='';self.update()

class Select(QComboBox):
    """A scale-independent disclosure mark, also on high DPI displays."""
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(self.palette().text().color(),1.35,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        p.setOpacity(.76 if self.isEnabled() else .35)
        x=self.width()-17;y=self.height()*.5
        path=QPainterPath();path.moveTo(x-3.5,y-1.5);path.lineTo(x,y+1.75);path.lineTo(x+3.5,y-1.5)
        p.drawPath(path);p.end()

class Hold(QPushButton):
    def __init__(self,text,callback):
        super().__init__(text);self.setObjectName('primary');self.setAccessibleName(text)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(360)
        self.timer.timeout.connect(self.fire);self.request=callback;self.clicked.connect(self.request)
        self.setCursor(Qt.PointingHandCursor);self.setAutoDefault(False)
    def fire(self):
        if self.isVisible() and self.hasFocus() and self.isEnabled():
            self.setDown(False);self.request()
    def focusOutEvent(self,e):self.setDown(False);self.timer.stop();super().focusOutEvent(e)
    def keyPressEvent(self,e):
        if e.key()==Qt.Key_Space:
            if not e.isAutoRepeat() and not e.modifiers():self.timer.start();self.setDown(True)
            e.accept();return
        if e.key() in (Qt.Key_Enter,Qt.Key_Return):self.request();return
        super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if e.key()==Qt.Key_Space:
            if not e.isAutoRepeat():self.timer.stop();self.setDown(False)
            e.accept();return
        super().keyReleaseEvent(e)

def model_options(combo,en):
    for key,spec in MODELS.items():
        combo.addItem(('Offline' if en else 'Локально') if key=='local' else spec.label,key)
    combo.setMinimumWidth(95);combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setAccessibleName('Model' if en else 'Модель')

def efforts(combo,key,en):
    levels={'auto':'Авто','low':'Низький','medium':'Середній','high':'Високий','xhigh':'Максимальний','none':'Без роздумів','minimal':'Мінімальний'}
    combo.clear()
    for v in MODELS[key].levels:combo.addItem(v.title() if en else levels[v],v)
    combo.setEnabled(combo.count()>1)
    combo.setAccessibleName('Thinking' if en else 'Мислення')

