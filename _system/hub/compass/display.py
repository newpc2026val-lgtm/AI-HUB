"""Native Skyline surfaces. OpenSky Qt ports in .upstream; licenses in .notices."""
import math,os
from PySide6.QtCore import Qt,QTimer,QRectF,QPoint,QPointF,QRect,QSize,QPropertyAnimation,QEasingCurve,QAbstractNativeEventFilter
from PySide6.QtGui import QPainter,QColor,QPen,QBrush,QLinearGradient,QRadialGradient,QPainterPath,QFont,QKeySequence,QShortcut
from PySide6.QtWidgets import QApplication,QWidget,QDialog,QFrame,QLineEdit,QGraphicsDropShadowEffect
from .widgets import row,lay,Select,btn,label,model_options,efforts,theme
from .upstream import BarBounds

class Constellation(QWidget):
    """Local vector mountain elevation display. No external assets."""
    def __init__(self,owner):
        super().__init__()
        self.setMinimumHeight(158);self.setMaximumHeight(170);self.owner=owner;self.t=0.
        self.timer=QTimer(self);self.timer.setInterval(50);self.timer.timeout.connect(self.step)
        self.setAccessibleName("Skyline")
    def step(self):self.t+=.032;self.update()
    def showEvent(self,e):
        if not self.owner.reduced:self.timer.start()
    def hideEvent(self,e):self.timer.stop()
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        w=self.width();h=self.height();t=self.t
        r=QRectF(self.rect());path=QPainterPath();path.addRoundedRect(r,21,21);p.setClipPath(path)
        deep=self.owner.dark
        sky=QLinearGradient(0,0,w,h);sky.setColorAt(0,QColor('#102436'));sky.setColorAt(.65,QColor('#134066'));sky.setColorAt(1,QColor('#227f97'))
        p.fillRect(r,sky)
        x0=w*.766;y0=h*.44
        p.setPen(Qt.NoPen)
        dawn=QRadialGradient(x0,y0,138);dawn.setColorAt(0,QColor(124,248,219,143));dawn.setColorAt(1,QColor(66,204,210,0));p.fillRect(r,dawn)
        for i in range(46):
            u=(i*79.86+18)%(w+30);v=(i*i*4.57+33)%h
            p.setBrush(QColor(205,241,255,int(72+60*math.sin(i+t))))
            p.drawEllipse(QPointF(u,v),.9 if i%4 else 1.6,.9 if i%4 else 1.6)
        p.setPen(QPen(QColor(173,255,238,52),1));p.setBrush(Qt.NoBrush)
        for radius in (38,62,90,116):
            p.drawEllipse(QPointF(x0,y0),radius,radius)
        p.setPen(Qt.NoPen);p.setBrush(QColor(183,254,237,223))
        p.drawEllipse(QPointF(x0,y0),19,19)
        for i in range(8):
            p.setPen(QPen(QColor(92,211,224,185-i*13),.9))
            ridge=QPainterPath();ridge.moveTo(0,h)
            for x in range(0,w+5,3):
                u=x/w
                y=h*(.86+.085*math.sin(12*u+t*.35+i*.31)+.035*math.sin(31*u+i*.24)
                      -.23*math.exp(-((u-.80+i*.012)/.10)**2)) + i*6
                ridge.lineTo(x,y)
            ridge.lineTo(w,h);ridge.closeSubpath()
            p.setBrush(QColor(11,35,58,131));p.drawPath(ridge)
        p.setPen(QColor('#c7e5ff'));p.setFont(QFont('Segoe UI',9,QFont.DemiBold))
        p.drawText(23,32,'S K Y L I N E    /    '+self.owner.t('ПУЛЬТ','DESKTOP'))
        p.setPen(QColor('#ffffff'));p.setFont(QFont('Segoe UI',21 if w>470 else 16,QFont.DemiBold))
        p.drawText(21,73,self.owner.t('Що зробити?','What can I do?'))
        p.setFont(QFont('Segoe UI',10));p.setPen(QColor('#cae3ff'))
        p.drawText(23,101,self.owner.t('Утримуй пробіл для виклику','Hold Space to summon') if w>490 else 'Space  ·  Esc')
        p.end()

class ScreenBar(QDialog):
    def __init__(self,owner):
        super().__init__(owner,Qt.Dialog|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
        self.owner=owner;self.setObjectName('Prompt');self.setStyleSheet(theme(owner.dark))
        self.setAttribute(Qt.WA_TranslucentBackground);self.setWindowModality(Qt.WindowModal)
        self.zone=owner.zone();self.setGeometry(self.zone.geometry())
        self.panel=QFrame(self);self.panel.setObjectName('Card');v=lay(self.panel,gap=11,pad=19)
        fx=QGraphicsDropShadowEffect(self.panel);fx.setOffset(0,7);fx.setBlurRadius(46);fx.setColor(QColor(7,24,48,92));self.panel.setGraphicsEffect(fx)
        self.box=QLineEdit(owner.task.text());self.box.setObjectName('task');self.box.setMaxLength(600);self.box.setClearButtonEnabled(True)
        self.box.setAccessibleName(owner.task.accessibleName());self.box.setPlaceholderText(owner.task.placeholderText());self.box.returnPressed.connect(self.go)
        self.model=Select();model_options(self.model,owner.en);self.model.setCurrentIndex(owner.model.currentIndex())
        self.effort=Select();efforts(self.effort,self.model.currentData(),owner.en);self.effort.setCurrentIndex(owner.level.currentIndex())
        self.model.currentIndexChanged.connect(lambda _:efforts(self.effort,self.model.currentData(),owner.en))
        self.send=btn(owner.t('Виконати  ↵','Run  ↵'),self.go,'primary')
        v.addLayout(row((label('Skyline    /    '+owner.target.currentText(),'signal'),1),btn('Esc',self.reject,'link')))
        v.addWidget(self.box)
        if self.width()>560:v.addLayout(row((self.model,5),(self.effort,3),self.send))
        else:v.addWidget(self.model);v.addLayout(row((self.effort,1),self.send))
        self.anim=QPropertyAnimation(self.panel,b'pos',self)
        self.pulse=QTimer(self);self.pulse.setInterval(42);self.pulse.timeout.connect(self.wave);self.t=0.
    def wave(self):self.t+=.055;self.update()
    def showEvent(self,e):
        area=self.zone.geometry();self.setGeometry(area);usable=self.zone.availableGeometry().translated(-area.x(),-area.y())
        self.panel.setFixedWidth(max(160,min(692,usable.width()-24)));self.panel.adjustSize()
        x,y,w,h=BarBounds().place((usable.x()+12,usable.y(),usable.width()-24,usable.height()),None,self.panel.height())
        pt=QPoint(x,y);self.panel.move(pt)
        if not self.owner.reduced:
            self.anim.setStartValue(pt+QPoint(0,100));self.anim.setEndValue(pt);self.anim.setDuration(380)
            self.anim.setEasingCurve(QEasingCurve.OutQuint);self.anim.start();self.pulse.start()
        self.box.setFocus()
    def paintEvent(self,e):
        p=QPainter(self);r=self.rect();p.fillRect(r,QColor(5,17,34,44))
        g=QLinearGradient(r.topLeft(),r.bottomRight())
        g.setColorAt(0,QColor('#55d9c4'));g.setColorAt(.5+.26*math.sin(self.t),QColor('#5484ff'));g.setColorAt(1,QColor('#64ebc9'))
        p.setBrush(Qt.NoBrush);p.setRenderHint(QPainter.Antialiasing)
        for j in range(21,0,-1):
            p.setOpacity(.013+(.043*(1-j/21)**2) if j>1 else .95)
            p.setPen(QPen(g,j*3.2));p.drawRoundedRect(QRectF(r).adjusted(1,1,-1,-1),15,15)
        p.end()
    def go(self):
        if self.box.text().strip():self.accept()

# opensky/app/overlay.js: numbers mode maps each point to a 1-based badge.
# Native Qt windows are input-transparent, never steal focus, and expire.
class Markers(QWidget):
    def __init__(self,screen,rects):
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowTransparentForInput|Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground);self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setGeometry(screen.geometry());self.points=[];g=screen.geometry();d=screen.devicePixelRatio()
        for i,(x,y,right,bottom) in enumerate(rects,1):
            rect=QRectF((x-g.x())/d,(y-g.y())/d,(right-x)/d,(bottom-y)/d)
            if QRectF(self.rect()).contains(rect.center()):self.points.append((i,rect))
        self.timeout=QTimer(self);self.timeout.setSingleShot(True);self.timeout.timeout.connect(self.close)
        self.timeout.start(3100)
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setFont(QFont('Segoe UI',9,QFont.Bold))
        for num,r in self.points:
            p.setPen(QPen(QColor('#349ef9'),1.6));p.setBrush(QColor(44,157,241,36));p.drawRoundedRect(r,7,7)
            pt=r.center();p.setBrush(QColor('#164481'));p.setPen(QPen(QColor('#ccf5ff'),1.1))
            p.drawEllipse(pt,11,11);p.setPen(Qt.white);p.drawText(QRectF(pt.x()-11,pt.y()-11,22,22),Qt.AlignCenter,str(num))
        p.end()

class KeyRoute(QAbstractNativeEventFilter):
    """Optional user-enabled Win32 shortcut. No raw input or keyboard hooks."""
    ID=0x48D3
    def __init__(self,owner):super().__init__();self.owner=owner;self.live=False
    def enable(self):
        if self.live:return True
        if os.name!='nt':return False
        import ctypes
        if not ctypes.windll.user32.RegisterHotKey(None,self.ID,0x4003,0x20):return False
        QApplication.instance().installNativeEventFilter(self)
        self.live=True;return True
    def stop(self):
        if self.live:
            import ctypes
            ctypes.windll.user32.UnregisterHotKey(None,self.ID)
            QApplication.instance().removeNativeEventFilter(self)
            self.live=False
    def nativeEventFilter(self,eventType,message):
        if self.live and self.owner.isVisible() and bytes(eventType) in (b'windows_generic_MSG',b'windows_dispatcher_MSG'):
            import ctypes,ctypes.wintypes as W
            msg=W.MSG.from_address(int(message))
            if msg.message==0x0312 and msg.wParam==self.ID and (msg.lParam>>16)==0x20 and (msg.lParam&3)==3:
                QTimer.singleShot(0,self.owner.compose)
                return True,0
        return False,0
