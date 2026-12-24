"""Single visual grammar for the desktop Telegram operator workspace."""
import hashlib
from functools import lru_cache
from pathlib import Path
from PySide6.QtCore import QSize,Qt,QPointF
from PySide6.QtGui import QFontDatabase,QPen,QColor,QPainter,QPolygonF
from PySide6.QtWidgets import QStylePainter,QStyle,QStyleOptionComboBox,QCheckBox,QComboBox,QHBoxLayout,QLabel,QSizePolicy,QWidget

LIGHT = ("#f6f7f8", "#ffffff", "#171e22", "#4e5d67", "#c6cfd5", "#195f55",
         "#eff6f4", "#16473f", "#a73432", "#e8edf0", "#2864be", "#e1e7eb")
DARK = ("#0b0b0c", "#151517", "#f4f4f5", "#b4b4bb", "#38383b", "#e4e4e7",
        "#212124", "#f4f4f5", "#fca5a5", "#27272b", "#e4e4e7", "#29292c")
GRAPHITE = ("#1b1c1f", "#222327", "#ececee", "#b0b0b6", "#48494f", "#e4e4e7",
            "#26272b", "#ececee", "#fca5a5", "#2f3035", "#e4e4e7", "#36373b")
WARM = ("#fbfaf7", "#ffffff", "#1b1915", "#57514a", "#d7d2c8", "#25221e",
        "#faf8f4", "#25221e", "#9c211e", "#f0ede6", "#44413a", "#e4ded4")

def palette(theme):
    if theme=="graphite":return GRAPHITE
    if theme=="warm":return WARM
    return DARK if theme is True or theme=="dark" else LIGHT

@lru_cache(maxsize=1)
def native_font():
    font=Path(__file__).absolute().parent/"fonts/Inter-Regular-Variable.ttf"
    try:
        if font.resolve()!=font or font.stat().st_size!=876576:return "Segoe UI"
        raw=font.read_bytes()
        if hashlib.sha256(raw).hexdigest()!="29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031":return "Segoe UI"
        families=QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFontFromData(raw))
        return "Inter" if "Inter" in families else "Segoe UI"
    except (OSError,RuntimeError):
        return "Segoe UI"
def css(theme):
    bg,surface,ink,muted,edge,accent,signal,signal_ink,danger,soft,focus,rule=palette(theme)
    return f"""
      QWidget#tgPanel, QWidget#tgCanvas, QScrollArea#tgScroll {{
          background:{bg}; color:{ink}; font-family: '{native_font()}'; font-size:14px; }}
      QWidget#tgContent {{ background:transparent; }}
      QLabel {{ background:transparent; color:{ink}; font-family: '{native_font()}'; }}
      QLabel[tgRole="appLabel"] {{ color:{accent}; font-size:13px; font-weight:600; }}
      QLabel[tgRole="headline"] {{ font-size:30px; font-weight:650; }}
      QLabel[tgRole="intro"] {{ color:{muted}; font-size:15px; }}
      QLabel[tgRole="group"] {{ font-size:17px; font-weight:650; }}
      QLabel[tgRole="field"] {{ font-size:13px; font-weight:620; }}
      QLabel[tgRole="muted"] {{ color:{muted}; font-size:13px; }}
      QLabel[tgRole="flag"] {{ color:{signal_ink}; background:{signal};
                            padding: 5px 9px; border-radius:6px; font-weight:650; }}
      QLabel[tgRole="flag"][deletionArmed="true"] {{ color:{danger}; background:{soft}; }}
      QLabel#tgNotice {{ color:{signal_ink}; background:{signal}; padding:8px 18px; font-weight:600; }}
      QFrame[tgRole="surface"] {{ background:{surface}; border:1px solid {edge}; border-radius:10px; }}
      QFrame[tgRole="rule"] {{ background:{rule}; border:0; min-height:1px; max-height:1px; }}
      QTabBar::tab {{ color:{muted}; background:transparent; border-bottom:2px solid {rule};
                     padding:7px 13px; min-height:27px; font-weight:600; }}
      QTabBar::tab:hover {{ color:{ink}; background:{soft}; }}
      QTabBar::tab:selected {{ color:{ink}; border-bottom-color:{accent}; }}
      QTabBar::tab:focus {{ color:{ink}; border-bottom-color:{focus}; background:{soft}; }}
      QLineEdit, QPlainTextEdit, QComboBox {{
          background:{surface}; color:{ink}; border:1px solid {edge}; border-radius:6px;
          selection-background-color:{signal}; selection-color:{ink}; padding:5px 9px; }}
      QLineEdit:read-only, QPlainTextEdit:read-only {{ background:{bg}; }}
      QComboBox QAbstractItemView {{ color:{ink}; background:{surface}; selection-background-color:{signal};
                                      selection-color:{signal_ink}; border:1px solid {edge}; }}
      QComboBox::drop-down {{ width:24px; border:0; }}
      QComboBox::down-arrow {{ width:0; height:0; }}
      QComboBox:disabled, QLineEdit:disabled {{ color:{muted}; background:{soft}; }}
      QPushButton {{
          color:{ink}; background:{surface}; border:1px solid {edge};
          border-radius:6px; font-weight:600; padding:3px 13px; }}
      QPushButton:hover {{ background:{soft}; border-color:{muted}; }}
      QPushButton:pressed {{ background:{signal}; border-color:{accent}; }}
      QPushButton[tgRole="primary"] {{ background:{signal}; color:{signal_ink}; border-color:{accent}; }}
      QPushButton[tgRole="primary"]:hover {{ border-color:{focus}; background:{soft}; }}
      QPushButton[tgRole="danger"] {{ color:{danger}; }}
      QPushButton[tgRole="link"] {{ color:{accent}; background:transparent; border-color:transparent; }}
      QPushButton[tgRole="link"]:hover {{ border-color:{edge}; background:{soft}; }}
      QPushButton:disabled, QPushButton[tgRole="primary"]:disabled, QPushButton[tgRole="danger"]:disabled {{
          background:{bg}; color:{muted}; border-color:{rule}; }}
      QPushButton:focus, QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus {{
          border:2px solid {focus}; }}
      QCheckBox::indicator {{
          width:18px; height:18px; border:1px solid {muted}; border-radius:4px; background:{surface}; }}
      QCheckBox::indicator:checked {{ border:4px solid {accent}; background:{signal_ink}; }}
      QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color:{focus}; }}
      QCheckBox:focus {{ border:1px solid {focus}; border-radius:4px; }}
      QScrollBar:vertical {{ background:{bg}; width:11px; margin:4px 1px; border:0; }}
      QScrollBar::handle:vertical {{ background:{edge}; border-radius:4px; min-height:33px; }}
      QScrollBar::handle:vertical:hover {{ background:{muted}; }}
      QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
      QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background:transparent; }}
      QMessageBox {{ background:{bg}; color:{ink}; }}

      QWidget#tgPanel, QWidget#tgCanvas, QScrollArea#tgScroll,
      QScrollArea#tgScroll > QWidget {{ background:{bg}; }}
      QWidget#tgContent, QWidget#tgDeskBody, QWidget#tgDeskHead, QWidget#tgEvents,
      QWidget#tgEventRow {{ background:transparent; }}
      QLabel[tgRole="headline"] {{ font-size:25px; font-weight:640; }}
      QLabel[tgRole="drawerTitle"] {{ font-size:23px; font-weight:650; }}
      QLabel[tgRole="group"] {{ color:{muted}; font-size:13px; font-weight:600; }}
      QLabel[tgRole="entry"] {{ color:{ink}; font-size:13px; font-weight:570; }}
      QLabel[tgRole="caption"] {{ color:{muted}; font-size:12px; }}
      QLabel[tgRole="time"] {{ color:{muted}; font:11px 'Cascadia Code','Consolas'; }}
      QLabel[tgRole="flag"] {{ background:{soft}; color:{ink}; padding:4px 8px; }}
      QFrame[tgRole="homeList"] {{ background:{surface}; border:1px solid {rule}; border-radius:18px; }}
      QFrame[tgRole="linkLine"] {{ background:transparent; border:0; border-bottom:1px solid {rule}; }}
      QFrame[tgRole="surface"] {{ border:1px solid {rule}; }}
      QPushButton[tgRole="primary"] {{ background:{ink}; color:{bg}; border-color:{ink}; }}
      QPushButton[tgRole="primary"]:hover {{ background:{accent}; color:{bg}; border-color:{accent}; }}
      QPushButton[tgRole="primary"]:disabled {{ color:{muted}; background:{soft}; border-color:{rule}; }}
      QPushButton[tgRole="link"] {{ color:{muted}; padding:3px 7px; }}
      QPushButton[tgRole="link"]:hover {{ color:{ink}; }}
      QPushButton[tgRole="link"]:focus, QPushButton[tgRole="primary"]:focus {{ border:2px solid {focus}; }}
      QWidget#tgDrawer {{ background:transparent; }}
      QPushButton#tgShade {{ background:rgba(8,9,10,72); border:0; border-radius:0; }}
      QFrame#tgSheet, QWidget#tgDrawerBody, QScrollArea#tgDrawerScroll,
      QScrollArea#tgDrawerScroll > QWidget {{ background:{surface}; }}
      QFrame#tgSheet {{ border-left:1px solid {edge}; }}
      QPushButton#tgDrawerClose {{ background:transparent; border-color:transparent; }}
      QPushButton#tgDrawerClose:focus {{ border:2px solid {focus}; }}
      QPushButton#tgDrawerClose:hover {{ background:{soft}; }}

    """

class ConsentControl(QWidget):
    """Native checkbox semantics with a wrapping clickable label."""
    def __init__(self, text):
        super().__init__()
        self.check=QCheckBox()
        self.check.setAccessibleName(text)
        self.check.setFixedSize(QSize(26,35))
        label=ConsentText(self.check,text)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum)
        q=QHBoxLayout(self);q.setContentsMargins(0,2,0,2);q.setSpacing(6)
        q.addWidget(self.check,0,Qt.AlignTop);q.addWidget(label,1)
        self.setMinimumHeight(41)
    def isChecked(self):return self.check.isChecked()
    def setChecked(self,on):self.check.setChecked(on)

class ConsentText(QLabel):
    def __init__(self,check,text):
        super().__init__(text)
        self.check=check
        self.setCursor(Qt.PointingHandCursor)
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.check.setFocus(Qt.MouseFocusReason);self.check.click();event.accept()
        else:super().mouseReleaseEvent(event)

class Selector(QComboBox):
    """Crisp scale-independent disclosure glyph; the control remains a real combo box."""
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
    def paintEvent(self,event):
        # Native painting preserves keyboard/accessibility semantics; elide rather than
        # cut a selected label at the disclosure glyph as the previous custom selector did.
        sp=QStylePainter(self);choice=QStyleOptionComboBox();self.initStyleOption(choice)
        sp.drawComplexControl(QStyle.CC_ComboBox,choice)
        choice.currentText=self.fontMetrics().elidedText(choice.currentText,Qt.ElideRight,max(0,self.width()-40))
        sp.drawControl(QStyle.CE_ComboBoxLabel,choice);sp.end()
        if not self.isEnabled():return
        theme=self.owner.state[2] if self.owner.state else False
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);pen=QPen(QColor(palette(theme)[3]),1.55)
        pen.setCapStyle(Qt.RoundCap);pen.setJoinStyle(Qt.RoundJoin);p.setPen(pen)
        x=self.width()-15.5;y=self.height()/2-.5
        p.drawPolyline(QPolygonF([QPointF(x-4,y-1.5),QPointF(x,y+2.5),QPointF(x+4,y-1.5)]));p.end()

# Signal design adapted from the owner's variant-1-signal.html, not imported or executed.
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication
ACCENT_STOPS={
 "blue":("#2563eb","#2563eb"),"sky":("#0284c7","#0284c7"),"violet":("#7c3aed","#7c3aed"),
 "green":("#16a34a","#16a34a"),"teal":("#0d9488","#0d9488"),"orange":("#ea580c","#ea580c"),
 "pink":("#db2777","#db2777"),"red":("#dc2626","#dc2626"),"lagoon":("#184bdb","#0aaeb0"),
 "tangerine":("#cd2554","#f8950d"),"polar":("#6331d9","#04b99b"),"orchard":("#007863","#87c10f"),
 "peony":("#8820ab","#ec3878"),"mono":("#18181b","#18181b")}
def mix(a,b,k):
    a,b=QColor(a),QColor(b)
    return QColor.fromRgb(*(round(x*(1-k)+y*k) for x,y in zip(a.getRgb()[:3],b.getRgb()[:3]))).name()
def lum(a):
    c=[x/255 for x in QColor(a).getRgb()[:3]];c=[t/12.92 if t<=0.04045 else ((t+0.055)/1.055)**2.4 for t in c]
    return sum(x*y for x,y in zip(c,(.2126,.7152,.0722)))
def contrast(a,b):
    x,y=sorted((lum(a),lum(b)))
    return (y+.05)/(x+.05)
def readable(col,bg,goal=4.6):
    target="#ffffff" if contrast("#ffffff",bg)>contrast("#000000",bg) else "#000000"
    for i in range(21):
        out=mix(col,target,i/20)
        if contrast(out,bg)>=goal:return out
    return target
def tokens(theme,key="blue",forced=False):
    key=key if key in ACCENT_STOPS else "blue"
    base,surface,ink,muted,edge,*_=palette(theme)
    ac,ac2=ACCENT_STOPS[key]
    if forced:
        pal=QApplication.palette()
        def c(role):return pal.color(QPalette.Active,role).name()
        return dict(bg=c(QPalette.Window),card=c(QPalette.Base),card2=c(QPalette.Base),hero=c(QPalette.Window),
          glow=c(QPalette.Window),ink=c(QPalette.WindowText),muted=c(QPalette.WindowText),edge=c(QPalette.WindowText),
          line=c(QPalette.WindowText),accent=c(QPalette.Highlight),accent2=c(QPalette.Highlight),on=c(QPalette.HighlightedText),
          link=c(QPalette.Link),mark=c(QPalette.WindowText),pressed=c(QPalette.Base),chart=c(QPalette.WindowText),
          pos=c(QPalette.WindowText),danger=c(QPalette.WindowText),warn=c(QPalette.WindowText),forced=True)
    dark=lum(base)<.28
    # Never tint the shell with saturated colour. Preserve the actual warm/graphite surface.
    if key=="mono":ac=ac2=("#d1d2d6" if dark else "#323337")
    card=mix(surface,ac,.035);card2=mix(surface,ac,.016)
    hero=mix(card,ac,.08);glow=mix(card,ac2,.21 if dark else .12)
    # Primary button uses one foreground across the entire gradient.
    on="#121419" if dark else "#ffffff";atarget="#ffffff" if dark else "#000000"
    def fill(x):
        for i in range(21):
            f=mix(x,atarget,i/20)
            if contrast(f,on)>=4.7:return f
        return atarget
    ink=readable(ink,card);muted=readable(muted,card)
    return dict(bg=base,card=card,card2=card2,hero=hero,glow=glow,ink=ink,muted=muted,
        edge=mix(edge,ac,.13),line=mix(card,muted,.24),accent=fill(ac),accent2=fill(ac2),on=on,
        link=readable(ac,card),mark=readable(ac,glow),pressed=mix(card,ac,.10),
        chart=readable(ac2,card,3.5),pos=readable("#329a80",card),danger=readable("#d94c67",card),
        warn=readable("#ae7616",card),forced=False)

def signal_css(theme,key="blue",forced=False):
    p=tokens(theme,key,forced)
    return css(theme)+"""
        QWidget#tgPanel, QWidget#tgCanvas, QScrollArea#tgScroll, QScrollArea#tgScroll > QWidget {background:%(bg)s;}
        QLabel {color:%(ink)s;} QLabel[tgRole="headline"] {font-size:29px; font-weight:700;}
        QLabel[tgRole="appLabel"] {color:%(link)s; font-size:11px; font-weight:700; letter-spacing:1px;}
        QLabel[tgRole="caption"], QLabel[tgRole="intro"], QLabel[tgRole="muted"], QLabel[tgRole="time"] {color:%(muted)s;}
        QLabel[tgRole="group"] {color:%(ink)s; font-size:14px; font-weight:650;}
        QLabel[tgRole="heroTitle"] {color:%(ink)s; font-weight:700; font-size:23px;}
        QLabel[tgRole="metric"] {color:%(link)s; font-weight:700; font-size:22px;}
        QLabel[tgRole="signalFlag"] {color:%(mark)s; background:%(hero)s; border:1px solid %(edge)s; padding:3px 9px; border-radius:10px; font-size:12px; font-weight:650;}
        QLabel[tgRole="signalFlag"][activeFlag="true"] {color:%(pos)s;}
        QFrame[tgRole="homeList"], QFrame[tgRole="surface"], QFrame[tgRole="signalCard"], QFrame[tgRole="metricCard"] {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 %(card)s, stop:1 %(card2)s); border:1px solid %(edge)s; border-radius:14px;}
        QFrame[tgRole="signalHero"] {background:qlineargradient(x1:0,y1:1,x2:1,y2:0,stop:0 %(hero)s,stop:0.55 %(card)s,stop:1 %(glow)s); border:1px solid %(edge)s;border-radius:18px;}
        QFrame[tgRole="signalPlot"], QFrame[tgRole="segment"] {background:%(bg)s; border:1px solid %(edge)s;border-radius:10px;}
        QLineEdit, QComboBox, QPlainTextEdit {background:%(bg)s; color:%(ink)s; border:1px solid %(edge)s; border-radius:8px;}
        QPushButton {background:%(card)s; color:%(ink)s; border:1px solid %(edge)s; border-radius:8px; padding:4px 12px;}
        QPushButton:hover {background:%(pressed)s;}
        QPushButton[tgRole="primary"], QPushButton[tgRole="segment"]:checked {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 %(accent)s,stop:1 %(accent2)s); color:%(on)s; border:1px solid %(accent)s;}
        QPushButton[tgRole="primary"]:hover {background:%(accent2)s; color:%(on)s;}
        QPushButton[tgRole="primary"]:disabled {background:%(card)s; color:%(muted)s;border:1px solid %(line)s;}
        QPushButton[tgRole="link"] {color:%(link)s; border:1px solid transparent;background:transparent;}
        QPushButton[tgRole="segment"] {background:transparent;color:%(muted)s;border:1px solid transparent;}
        QPushButton[tgRole="danger"] {color:%(danger)s;}
        QPushButton:focus, QPushButton[tgRole="link"]:focus, QPushButton[tgRole="primary"]:focus, QPushButton[tgRole="segment"]:focus, QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {border:2px solid %(mark)s;}
        QFrame[tgRole="rule"] {background:%(line)s;}
        QLabel[tgRole="eventPoint"] {color:%(muted)s;font-size:11px;}
        QLabel[tgRole="eventPoint"][tone="danger"] {color:%(danger)s;}
        QLabel[tgRole="eventPoint"][tone="warn"] {color:%(warn)s;}
        QLabel[tgRole="eventPoint"][tone="ok"] {color:%(pos)s;}
        QWidget#tgEventRow {border-bottom:1px solid %(line)s;}
        QLabel[tgRole="chartEmpty"] {color:%(muted)s;font-size:11px;}
    """%p

# Native controls deliberately keep their actions and keys out of the renderer.
# Source of truth: Home .strip-btn/.model-pill, .home-card-head/.recent-item and .menu-item.
HOME_PALETTE={'light': ['#ffffff', '#ffffff', '#fafafa', '#f3f3f4', '#0a0a0b', '#4b4b52', '#0a0a0b', '#ffffff'], 'warm': ['#fbfaf7', '#ffffff', '#faf8f4', '#f0ede6', '#1b1915', '#57514a', '#0a0a0b', '#ffffff'], 'dark': ['#0b0b0c', '#151517', '#19191c', '#212124', '#f4f4f5', '#b4b4bb', '#f4f4f5', '#0b0b0c'], 'graphite': ['#1b1c1f', '#222327', '#26272b', '#2f3035', '#ececee', '#b0b0b6', '#ececee', '#1b1c1f']}
def home_css(theme,key="blue",forced=False):
    p=tokens(theme,key,forced)
    if not forced:
        bg,surf,tray,sel,ink,muted,primary,on=HOME_PALETTE.get(theme,HOME_PALETTE['light'])
        p.update(bg=bg,card=surf,soft=tray,picked=sel,ink=ink,muted=muted,primary=primary,onprimary=on,
                 line=mix(surf,ink,.115),hover=mix(surf,ink,.07),mark=readable(p["accent"],surf,3.1))
    else:p.update(soft=p['card'],picked=p['pressed'],primary=p['accent'],onprimary=p['on'],hover=p['pressed'])
    return css(theme)+"""
      QWidget#tgPanel, QWidget#tgCanvas, QScrollArea#tgScroll, QScrollArea#tgScroll > QWidget {background:%(bg)s;color:%(ink)s;}
      QLabel {color:%(ink)s;}
      QLabel[tgRole="headline"] {font-size:26px;font-weight:690;}
      QLabel[tgRole="intro"], QLabel[tgRole="muted"], QLabel[tgRole="caption"],QLabel[tgRole="time"] {color:%(muted)s;}
      QLabel[tgRole="intro"] {font-size:13px;} QLabel[tgRole="group"] {font-size:13px;font-weight:630;color:%(muted)s;}
      QLabel[tgRole="field"] {font-size:12px;font-weight:600;color:%(muted)s;}
      QLabel[tgRole="flag"] {background:%(soft)s;color:%(ink)s;border-radius:7px;padding:3px 7px;}
      QFrame[tgRole="homeList"],QFrame[tgRole="surface"] {background:%(card)s;border:1px solid %(line)s;border-radius:16px;}
      QLabel[tgRole="metric"] {font-size:17px;font-weight:630;color:%(ink)s;}
      QWidget#tgEventRow {border:none;background:transparent;}
      QPushButton {font-size:13px;font-weight:560;background:%(soft)s;color:%(ink)s;border:1px solid %(line)s;border-radius:8px;padding:0px 9px;}
      QPushButton:hover {background:%(hover)s;border:1px solid %(line)s;}
      QPushButton:pressed {background:%(picked)s;border:1px solid %(line)s;}
      QPushButton[tgRole="primary"] {background:%(primary)s;color:%(onprimary)s;border:1px solid %(primary)s;}
      QPushButton[tgRole="primary"]:hover {background:%(primary)s;color:%(onprimary)s;border:1px solid %(mark)s;}
      QPushButton[tgRole="link"] {background:transparent;color:%(muted)s;border:1px solid transparent;}
      QPushButton[tgRole="link"]:hover {background:%(hover)s;color:%(ink)s;border:1px solid transparent;}
      QPushButton[tgRole="danger"] {color:%(danger)s;}
      QPushButton:disabled,QPushButton[tgRole="primary"]:disabled {color:%(muted)s;background:%(soft)s;border:1px solid %(line)s;}
      QLineEdit, QPlainTextEdit, QComboBox {font-size:13px;color:%(ink)s;background:%(soft)s;border:1px solid %(line)s;border-radius:8px;padding:3px 9px;}
      QComboBox {padding-right:24px;} QComboBox:hover {background:%(hover)s;}
      QComboBox:disabled {background:%(soft)s;color:%(muted)s;}
      QComboBox QAbstractItemView {background:%(card)s;color:%(ink)s;border:1px solid %(line)s;border-radius:12px;padding:5px;outline:none;}
      QComboBox QAbstractItemView::item {padding:6px 10px;min-height:23px;border-radius:9px;}
      QComboBox QAbstractItemView::item:selected {background:%(picked)s;color:%(ink)s;}
      QComboBox QAbstractItemView::item:hover {background:%(hover)s;color:%(ink)s;}
      QPushButton:focus,QPushButton[tgRole="link"]:focus,QPushButton[tgRole="primary"]:focus,QComboBox:focus,QLineEdit:focus,QPlainTextEdit:focus {border:1px solid %(mark)s;}
      QFrame[tgRole="rule"] {background:%(line)s;} QScrollBar:vertical {background:%(bg)s;width:8px;}
      QScrollBar::handle:vertical {background:%(line)s;}
    """%p
