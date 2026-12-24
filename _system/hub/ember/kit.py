# -*- coding: utf-8 -*-
"""Ember design kit: palettes, stylesheet, Lucide icons, bundled fonts and hand-painted widgets."""

import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import (
    Property, QAbstractAnimation, QByteArray, QEasingCurve, QObject, QPointF, QPropertyAnimation, QRectF, QSize, Qt,
    QTimer, Signal, Slot,
)
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

# ----------------------------------------------------------------------------- resources


def res_dir():
    """Folder holding the bundled fonts/ and icons/ (works frozen and from source)."""
    return Path(__file__).resolve().parent


# Inter (SIL OFL) for UI + headings, JetBrains Mono (SIL OFL) for code, numbers and paths.
# Both ship full Cyrillic, so Ukrainian and English finally render with the same metrics.
UI_FONT_FILES = (
    "Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf",
    "Inter-ExtraBold.ttf", "InterDisplay-SemiBold.ttf", "InterDisplay-Bold.ttf",
    "InterDisplay-ExtraBold.ttf",
)
MONO_FONT_FILES = ("JetBrainsMono-Regular.ttf", "JetBrainsMono-Medium.ttf", "JetBrainsMono-Bold.ttf")

_FONTS_READY = False


def load_fonts():
    """Register the bundled TTFs with Qt. Safe to call several times."""
    global _FONTS_READY
    if _FONTS_READY:
        return
    _FONTS_READY = True
    folder = res_dir() / "fonts"
    if not folder.is_dir():
        return
    for name in UI_FONT_FILES + MONO_FONT_FILES:
        path = folder / name
        if path.exists():
            QFontDatabase.addApplicationFont(str(path))


FONT_UI = ["Inter", "Segoe UI Variable Text", "Segoe UI", "Helvetica Neue", "Arial"]
FONT_DISPLAY = ["Inter Display", "Inter", "Segoe UI", "Arial"]
FONT_MONO = ["JetBrains Mono", "Cascadia Mono", "Consolas", "Menlo", "Courier New"]
UI_FAMILY = "'Inter','Segoe UI Variable Text','Segoe UI',Arial"
DISPLAY_FAMILY = "'Inter Display','Inter','Segoe UI',Arial"
MONO_FAMILY = "'JetBrains Mono','Cascadia Mono',Consolas,'Courier New'"

# Mistral colour ramp (yellow -> red). Columns of the pixel "M" use it left to right.
RAMP = ["#FFD800", "#FFAF00", "#FF8205", "#FA500F", "#E10500"]
M_GRID = ["X...X", "XX.XX", "X.X.X", "X...X", "X...X"]

LIGHT = dict(
    name="light", bg="#FFF8EC", surface="#FFFFFF", surface2="#FFF1D9", surface3="#FBE6C2",
    line="#EADCC3", line2="#DCC8A5", ink="#1D1812", text="#3A3126", muted="#685A49", dim="#786855",
    accent="#FF7A00", accent_hi="#FF9A2E", accent_soft="#FFE7C7", on_accent="#1D1812",
    vibe="#F4500B", vibe_soft="#FFE1D2", api="#E09B00", api_soft="#FFF0C2",
    green="#1F9D55", green_soft="#DDF5E6", red="#D7261E", red_soft="#FFE0DC",
    amber="#B87400", amber_soft="#FFEFC9", hero="#1D1812", hero_ink="#FFF3E0", hero_dim="#BBA98C",
    shadow="#8C5A1E", accent_ink="#A34508", api_ink="#805104", vibe_ink="#A4380B",
)
DARK = dict(
    name="dark", bg="#110D09", surface="#1B1510", surface2="#241C13", surface3="#2E2418",
    line="#372B1D", line2="#4A3A27", ink="#FFF3E0", text="#EADDC7", muted="#C3B39A", dim="#A99577",
    accent="#FF8A1F", accent_hi="#FFA84D", accent_soft="#3A2610", on_accent="#1A1109",
    vibe="#FF6A2B", vibe_soft="#3B1F12", api="#FFC21A", api_soft="#3A2D0A",
    green="#4BD584", green_soft="#143222", red="#FF5A4D", red_soft="#3C1713",
    amber="#FFC04D", amber_soft="#3A2A0D", hero="#0A0805", hero_ink="#FFF3E0", hero_dim="#A8957A",
    shadow="#000000", accent_ink="#FFAA5E", api_ink="#FFD066", vibe_ink="#FF9261",
)


class _Pal:
    pass


P = _Pal()


def set_theme(requested):
    """Apply 'light' | 'dark' | 'system'; returns the resolved name."""
    name = requested
    if requested not in ("light", "dark"):
        name = "light"
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                name = "dark"
        except Exception:
            pass
    selected=DARK if name=="dark" else LIGHT
    for k,v in selected.items():
        setattr(P, k, v)
    return name


set_theme("light")


def qc(color, alpha=None):
    c = QColor(color)
    if alpha is not None:
        c.setAlphaF(alpha)
    return c


def mix(a, b, t):
    ca, cb = QColor(a), QColor(b)
    return QColor(
        int(ca.red() + (cb.red() - ca.red()) * t),
        int(ca.green() + (cb.green() - ca.green()) * t),
        int(ca.blue() + (cb.blue() - ca.blue()) * t),
    )


def build_qss():
    return f"""
* {{ font-family: {UI_FAMILY}; font-size: 14px; color: {P.text}; outline: 0; }}
QMainWindow, QWidget#root {{ background: {P.bg}; }}
QWidget#page {{ background: transparent; }}
QToolTip {{ background: {P.ink}; color: {P.bg}; border: 0; padding: 7px 10px; border-radius: 7px;
  font-size: 12px; font-weight: 500; }}
QLabel {{ background: transparent; }}

QFrame#card {{ background: {P.surface}; border: 1px solid {P.line}; border-radius: 16px; }}
QFrame#card[tone="sunk"] {{ background: {P.surface2}; border: 1px solid {P.line}; }}
QFrame#hero {{ background: {P.hero}; border: 0; border-radius: 20px; }}
QFrame#hero QLabel {{ color: {P.hero_ink}; }}

QPushButton {{ border: 1px solid {P.line2}; background: {P.surface}; color: {P.ink};
  border-radius: 11px; padding: 9px 16px; font-weight: 600; }}
QPushButton:hover {{ background: {P.surface2}; border-color: {P.accent}; }}
QPushButton:pressed {{ background: {P.surface3}; }}
QPushButton:disabled {{ color: {P.dim}; background: {P.surface2}; border-color: {P.line}; }}
QPushButton[compact="true"] {{ padding: 6px 12px; border-radius: 10px; font-size: 13px; }}
QPushButton[variant="primary"] {{ background: {P.accent}; color: {P.on_accent}; border: 1px solid {P.accent}; font-weight: 700; }}
QPushButton[variant="primary"]:hover {{ background: {P.accent_hi}; border-color: {P.accent_hi}; }}
QPushButton[variant="primary"]:pressed {{ background: {P.vibe}; border-color: {P.vibe}; }}
QPushButton[variant="primary"]:disabled {{ background: {P.surface3}; color: {P.dim}; border-color: {P.surface3}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; color: {P.muted}; }}
QPushButton[variant="ghost"]:hover {{ background: {P.accent_soft}; color: {P.ink}; border-color: transparent; }}
QPushButton[variant="danger"] {{ background: transparent; color: {P.red}; border: 1px solid {P.red}; }}
QPushButton[variant="danger"]:hover {{ background: {P.red_soft}; }}
QPushButton[variant="hero"] {{ background: rgba(255,255,255,0.10); color: {P.hero_ink}; border: 1px solid rgba(255,255,255,0.18); }}
QPushButton[variant="hero"]:hover {{ background: rgba(255,138,31,0.28); border-color: {P.accent}; }}

QPushButton#tab {{ background: transparent; border: 0; border-radius: 11px; padding: 9px 15px;
  color: {P.muted}; font-weight: 600; text-align: left; }}
QPushButton#tab:hover {{ background: {P.surface2}; color: {P.ink}; }}
QPushButton#tab:checked {{ background: {P.ink}; color: {P.bg}; }}
QPushButton#tab:disabled {{ color: {P.dim}; }}

QFrame#seg {{ background: {P.surface2}; border: 1px solid {P.line}; border-radius: 12px; }}
QFrame#seg QPushButton {{ background: transparent; border: 0; border-radius: 9px; padding: 6px 14px;
  color: {P.muted}; font-weight: 600; font-size: 13px; }}
QFrame#seg QPushButton:hover {{ color: {P.ink}; background: transparent; }}
QFrame#seg QPushButton:checked {{ background: {P.ink}; color: {P.bg}; }}

QLineEdit, QPlainTextEdit, QComboBox {{ background: {P.surface}; border: 1px solid {P.line2}; border-radius: 11px;
  padding: 10px 13px; color: {P.ink}; selection-background-color: {P.accent}; selection-color: {P.on_accent}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 1px solid {P.accent}; }}
QPlainTextEdit {{ font-family: {MONO_FAMILY}; font-size: 13px; padding: 12px 14px; }}
QLineEdit[mono="true"] {{ font-family: {MONO_FAMILY}; font-size: 13px; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QComboBox QAbstractItemView {{ background: {P.surface}; border: 1px solid {P.line2}; selection-background-color: {P.accent};
  selection-color: {P.on_accent}; padding: 4px; outline: 0; }}

QScrollArea {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background:transparent; width:0px; max-width:0px; margin:0; }}
QScrollBar:horizontal {{ background:transparent; height:0px; max-height:0px; margin:0; }}
QScrollBar::add-line,QScrollBar::sub-line {{ height:0; width:0; }}

QTableWidget {{ background: transparent; border: 0; gridline-color: transparent; alternate-background-color: {P.surface2};
  selection-background-color: {P.accent_soft}; selection-color: {P.ink}; }}
QTableWidget::item {{ padding: 4px 10px; border: 0; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: transparent; color: {P.dim}; border: 0; border-bottom: 1px solid {P.line};
  padding: 8px 10px; font-size: 11px; font-weight: 700; text-align: left; }}

QListWidget {{ background: transparent; border: 0; }}
QListWidget::item {{ border-radius: 10px; padding: 0; margin: 2px 0; }}

QMenu {{ background: {P.surface}; border: 1px solid {P.line2}; border-radius: 12px; padding: 6px; }}
QMenu::item {{ padding: 8px 18px; border-radius: 7px; }}
QMenu::item:selected {{ background: {P.accent}; color: {P.on_accent}; }}
QMessageBox, QInputDialog, QDialog {{ background: {P.bg}; }}
"""


# ----------------------------------------------------------------------------- icons

def _pen(p, color, w=2.0):
    pen = QPen(QColor(color), w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _poly(p, pts, close=False):
    path = QPainterPath(QPointF(*pts[0]))
    for pt in pts[1:]:
        path.lineTo(QPointF(*pt))
    if close:
        path.closeSubpath()
    p.drawPath(path)


def _draw_icon(p, name, color):
    _pen(p, color)
    if name == "home":
        _poly(p, [(3, 11), (12, 3.5), (21, 11)])
        _poly(p, [(5.5, 9.5), (5.5, 20.5), (18.5, 20.5), (18.5, 9.5)])
        _poly(p, [(10, 20.5), (10, 14.5), (14, 14.5), (14, 20.5)])
    elif name == "models":
        for x, y in ((3.5, 3.5), (13.5, 3.5), (3.5, 13.5), (13.5, 13.5)):
            p.drawRoundedRect(QRectF(x, y, 7, 7), 2, 2)
    elif name == "prompts":
        p.drawRoundedRect(QRectF(4.5, 3, 15, 18), 3, 3)
        for y, x2 in ((8.5, 15.5), (12.5, 15.5), (16.5, 11.5)):
            p.drawLine(QPointF(8.5, y), QPointF(x2, y))
    elif name == "activity":
        for x, y in ((6, 12), (12, 4.5), (18, 9)):
            p.drawLine(QPointF(x, 20), QPointF(x, y))
    elif name == "settings":
        for y, kx in ((6.5, 8), (12, 16), (17.5, 10)):
            p.drawLine(QPointF(3.5, y), QPointF(20.5, y))
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(kx, y), 2.4, 2.4)
            p.setBrush(Qt.NoBrush)
    elif name == "copy":
        p.drawRoundedRect(QRectF(8.5, 8.5, 12, 12), 3, 3)
        _poly(p, [(15.5, 5.5), (15.5, 4.5), (5.5, 4.5), (4.5, 5.5), (4.5, 15.5), (5.5, 15.5)])
    elif name == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 40 * 16, 270 * 16)
        _poly(p, [(16.5, 2.5), (19.5, 6.5), (14.5, 8)])
    elif name == "folder":
        _poly(p, [(3, 7), (3, 19), (21, 19), (21, 8.5), (11.5, 8.5), (9.5, 5.5), (4.5, 5.5), (3, 7)], True)
    elif name == "eye":
        path = QPainterPath(QPointF(2.5, 12))
        path.quadTo(12, 2.5, 21.5, 12)
        path.quadTo(12, 21.5, 2.5, 12)
        p.drawPath(path)
        p.drawEllipse(QPointF(12, 12), 3.2, 3.2)
    elif name == "paste":
        p.drawRoundedRect(QRectF(5, 5, 14, 16), 3, 3)
        p.drawRoundedRect(QRectF(9, 2.5, 6, 4.5), 1.6, 1.6)
        p.drawLine(QPointF(8.5, 12), QPointF(15.5, 12))
        p.drawLine(QPointF(8.5, 16), QPointF(13.5, 16))
    elif name == "globe":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawEllipse(QPointF(12, 12), 4, 9)
        p.drawLine(QPointF(3, 12), QPointF(21, 12))
    elif name == "trash":
        p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
        _poly(p, [(9, 6.5), (9, 4), (15, 4), (15, 6.5)])
        _poly(p, [(6, 6.5), (7, 20.5), (17, 20.5), (18, 6.5)])
        p.drawLine(QPointF(10, 10.5), QPointF(10, 16.5))
        p.drawLine(QPointF(14, 10.5), QPointF(14, 16.5))
    elif name == "key":
        p.drawEllipse(QPointF(8, 15.5), 4.5, 4.5)
        _poly(p, [(11.3, 12.3), (20, 3.8)])
        p.drawLine(QPointF(16.5, 7.4), QPointF(19.2, 10.2))
    elif name == "play":
        p.setBrush(QColor(color))
        _poly(p, [(7, 4.5), (19, 12), (7, 19.5)], True)
    elif name == "check":
        _poly(p, [(4.5, 12.5), (10, 18), (19.5, 6.5)])
    elif name == "bolt":
        p.setBrush(QColor(color))
        _poly(p, [(13.5, 2.5), (5, 13.5), (11, 13.5), (10, 21.5), (19, 10), (13, 10)], True)
    elif name == "close":
        p.drawLine(QPointF(6, 6), QPointF(18, 18))
        p.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif name == "warn":
        _poly(p, [(12, 3.5), (21.5, 20), (2.5, 20)], True)
        p.drawLine(QPointF(12, 9.5), QPointF(12, 14.5))
        p.drawPoint(QPointF(12, 17.3))
    elif name == "info":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawLine(QPointF(12, 11), QPointF(12, 16.5))
        p.drawPoint(QPointF(12, 7.8))
    elif name == "save":
        _poly(p, [(4.5, 4.5), (16.5, 4.5), (19.5, 7.5), (19.5, 19.5), (4.5, 19.5)], True)
        p.drawRect(QRectF(8, 4.5, 7, 5))
        p.drawRect(QRectF(7.5, 13, 9, 6.5))
    elif name == "plus":
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "power":
        p.drawArc(QRectF(4.5, 5, 15, 15), 130 * 16, 280 * 16 * -1 + 0)
        p.drawLine(QPointF(12, 3), QPointF(12, 11))
    elif name == "arrow":
        _poly(p, [(5, 12), (19, 12)])
        _poly(p, [(13, 6), (19, 12), (13, 18)])
    elif name == "tray":
        p.drawRoundedRect(QRectF(3, 5, 18, 14), 3, 3)
        p.drawLine(QPointF(3, 15), QPointF(21, 15))
    else:
        p.drawEllipse(QPointF(12, 12), 8, 8)


# Lucide (ISC) icons are the primary source; the hand-drawn vectors above stay as a
# fallback for names that have no SVG (and if the bundled atlas is missing).
ICON_ALIASES = {
    "maximize": "maximize-2",
    "minimize": "minimize-2",
    "home": "house",
    "models": "layout-grid",
    "prompts": "file-text",
    "activity": "chart-column",
    "settings": "settings",
    "copy": "copy",
    "refresh": "refresh-cw",
    "folder": "folder",
    "eye": "eye",
    "paste": "clipboard-paste",
    "globe": "globe",
    "trash": "trash",
    "key": "key-round",
    "play": "play",
    "check": "check",
    "bolt": "zap",
    "close": "x",
    "warn": "triangle-exclamation-point",
    "info": "info",
    "save": "save",
    "plus": "plus",
    "power": "power",
    "arrow": "arrow-right",
    "tray": "panel-bottom",
}

_ICON_CACHE = {}


def _svg_markup(name):
    """Resolve the in-memory atlas; retain drawn vectors as the fallback."""
    try:
        from .icons import ICONS
    except ImportError:
        return ""
    return ICONS.get(name, "")


def _svg_pixmap(name, color, size, dpr, stroke=2.0):
    markup = _svg_markup(ICON_ALIASES.get(name, name))
    if not markup:
        return None
    col = QColor(color).name()
    markup = markup.replace("currentColor", col)
    if stroke != 2.0:
        markup = markup.replace('stroke-width="2"', 'stroke-width="%s"' % stroke)
    renderer = QSvgRenderer(QByteArray(markup.encode("utf-8")))
    if not renderer.isValid():
        return None
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


def icon_pixmap(name, color, size=20, dpr=2.0, stroke=2.0):
    """Render an icon. Lucide SVG when available, otherwise the built-in vector set."""
    key = (name, QColor(color).name(), size, dpr, stroke)
    pm = _ICON_CACHE.get(key)
    if pm is not None:
        return pm
    pm = _svg_pixmap(name, color, size, dpr, stroke)
    if pm is None:
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 24.0, size / 24.0)
        _draw_icon(p, name, color)
        p.end()
    _ICON_CACHE[key] = pm
    return pm


def make_icon(name, color, size=20, stroke=2.0):
    return QIcon(icon_pixmap(name, color, size, stroke=stroke))


class IconLabel(QLabel):
    def __init__(self, name, color, size=20, stroke=2.0):
        super().__init__()
        self.setFixedSize(size, size)
        self.setPixmap(icon_pixmap(name, color, size, stroke=stroke))
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_icon(self, name, color, size=20, stroke=2.0):
        self.setFixedSize(size, size)
        self.setPixmap(icon_pixmap(name, color, size, stroke=stroke))



# ----------------------------------------------------------------------------- pixel logo

def paint_pixel_m(p, x, y, cell, gap=0.0, ramp=True, color=None, radius=0.0):
    """Paint the 5x5 pixel M; columns follow the Mistral colour ramp."""
    for r, row in enumerate(M_GRID):
        for c, ch in enumerate(row):
            if ch != "X":
                continue
            col = QColor(RAMP[c] if ramp else (color or P.ink))
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x + c * cell, y + r * cell, cell - gap, cell - gap), radius, radius)


class PixelM(QWidget):
    def __init__(self, cell=6, gap=1.0, ramp=True, color=None):
        super().__init__()
        self._cell, self._gap, self._ramp, self._color = cell, gap, ramp, color
        self.setFixedSize(int(cell * 5), int(cell * 5))
        self.setAttribute(Qt.WA_TranslucentBackground)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_pixel_m(p, 0, 0, self._cell, self._gap, self._ramp, self._color, radius=max(0.5, self._cell * 0.12))


def app_pixmap(size=256):
    """Application icon: warm-black tile, glowing orange edge, pixel M."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(s * 0.04, s * 0.04, s * 0.92, s * 0.92), s * 0.22, s * 0.22)
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0.0, QColor("#2A2118"))
    g.setColorAt(1.0, QColor("#0F0B07"))
    p.fillPath(tile, QBrush(g))
    glow = QLinearGradient(0, s, s, 0)
    glow.setColorAt(0.0, QColor("#E10500"))
    glow.setColorAt(0.5, QColor("#FF8205"))
    glow.setColorAt(1.0, QColor("#FFD800"))
    p.setPen(QPen(QBrush(glow), max(2.0, s * 0.035)))
    p.setBrush(Qt.NoBrush)
    p.drawPath(tile)
    cell = s * 0.125
    ox = (s - cell * 5) / 2
    oy = (s - cell * 5) / 2
    paint_pixel_m(p, ox, oy, cell, gap=s * 0.012, ramp=True, radius=s * 0.012)
    p.end()
    return pm


# ----------------------------------------------------------------------------- basic widgets

def lbl(text="", size=14, weight=500, color=None, wrap=False, mono=False, align=None, display=False):
    """Text label. display=True picks Inter Display for large headings (tighter, more elegant)."""
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    if mono:
        fam = MONO_FAMILY
    else:
        fam = DISPLAY_FAMILY if (display or size >= 20) else UI_FAMILY
    w.setStyleSheet(
        f"QLabel {{ color: {color or P.text}; font-size: {size}px; font-weight: {weight}; font-family: {fam}; background: transparent; }}"
    )
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.NoTextInteraction)
    if align:
        w.setAlignment(align)
    return w


def pill(text, fg, bg, size=11):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(
        f"QLabel {{ color: {fg}; background: {bg}; border-radius: 9px; padding: 3px 10px; "
        f"font-size: {size}px; font-weight: 700; }}"
    )
    w.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return w


def make_card(tone=""):
    f = QFrame()
    f.setObjectName("card")
    if tone:
        f.setProperty("tone", tone)
    return f


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


# ----------------------------------------------------------------------------- animation helpers

def _reduced(widget):
    while widget is not None:
        owner = getattr(widget, "owner", None)
        if owner is not None and getattr(owner, "reduced", False):
            return True
        widget = widget.parentWidget()
    return False


def fade_in(widget, duration=260, delay=0, rise=0):
    """Fade a widget in (optionally sliding up by `rise` px). Safe to call repeatedly."""
    if widget is None or _reduced(widget):
        return None
    fx = QGraphicsOpacityEffect(widget)
    fx.setOpacity(0.0)
    widget.setGraphicsEffect(fx)
    anim = QPropertyAnimation(fx, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)

    if rise:
        base = widget.pos()
        pos_anim = QPropertyAnimation(widget, b"pos", widget)
        pos_anim.setDuration(duration)
        pos_anim.setStartValue(QPointF(base.x(), base.y() + rise).toPoint())
        pos_anim.setEndValue(base)
        pos_anim.setEasingCurve(QEasingCurve.OutCubic)
    else:
        pos_anim = None

    def _start():
        anim.start(QAbstractAnimation.DeleteWhenStopped)
        if pos_anim is not None:
            pos_anim.start(QAbstractAnimation.DeleteWhenStopped)

    def _cleanup():
        try:
            if widget.graphicsEffect() is fx:
                widget.setGraphicsEffect(None)
        except RuntimeError:
            pass

    anim.finished.connect(_cleanup)
    if delay:
        QTimer.singleShot(delay, fx, _start)
    else:
        _start()
    return anim


def stagger(widgets, duration=240, step=45, rise=8):
    """Fade a list of widgets in one after another."""
    for i, w in enumerate(widgets):
        fade_in(w, duration=duration, delay=i * step, rise=rise)


class Btn(QPushButton):
    def __init__(self, text="", variant="secondary", icon=None, compact=False):
        super().__init__(text.replace("&", "&&"))
        self._text = text.replace("&", "&&")
        self._icon_name = icon
        self._variant = variant
        self.setProperty("variant", variant)
        self.setProperty("compact", compact)
        self.setCursor(Qt.ArrowCursor)
        if icon:
            color = {"primary": P.on_accent, "danger": P.red, "hero": P.hero_ink}.get(variant, P.ink)
            if variant == "ghost":
                color = P.muted
            self.setIcon(make_icon(icon, color, 18, stroke=2.2))
            self.setIconSize(QSize(17, 17))

    def set_loading(self, on, text=""):
        self.setEnabled(not on)
        self.setText(text.replace("&", "&&") if on else self._text)



class Segmented(QFrame):
    changed = Signal(str)

    def __init__(self, options, initial=None):
        super().__init__()
        self.setObjectName("seg")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self._btns = {}
        self._value = initial or options[0][0]
        for key, text in options:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.ArrowCursor)
            b.setChecked(key == self._value)
            b.clicked.connect(lambda _=False, k=key: self.setValue(k, emit=True))
            lay.addWidget(b)
            self._btns[key] = b

    def value(self):
        return self._value

    def setValue(self, key, emit=False):
        if key not in self._btns:
            return
        changed = key != self._value
        self._value = key
        for k, b in self._btns.items():
            b.setChecked(k == key)
        if emit and changed:
            self.changed.emit(key)


class Switch(QCheckBox):
    """Native checkbox semantics with a custom sliding indicator."""

    def __init__(self, checked=False, accent=None):
        super().__init__()
        self.setFixedSize(46, 26)
        self.setCursor(Qt.ArrowCursor)
        super().setChecked(bool(checked))
        self._t = 1.0 if checked else 0.0
        self._accent = accent or P.accent
        self._anim = QPropertyAnimation(self, b"t", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_t(self):
        return self._t

    def _set_t(self, v):
        self._t = v
        self.update()

    t = Property(float, _get_t, _set_t)

    def hitButton(self, point):
        return self.rect().contains(point)

    def setChecked(self, on, animate=True):
        # Programmatic model changes must never trigger a user-settings write.
        old = self.blockSignals(True)
        try:
            super().setChecked(bool(on))
        finally:
            self.blockSignals(old)
        self._animate(on, animate)

    def _animate(self, on, animate=True):
        self._anim.stop()
        if animate and not _reduced(self):
            self._anim.setStartValue(self._t)
            self._anim.setEndValue(1.0 if on else 0.0)
            self._anim.start()
        else:
            self._t = 1.0 if on else 0.0
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        track = mix(P.line2, self._accent, self._t)
        p.setPen(QPen(QColor(P.ink), 1.5) if self.hasFocus() else Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, 9, 9)
        d = r.height() - 6
        x = r.left() + 3 + (r.width() - d - 6) * self._t
        p.setBrush(QColor(P.on_accent if self._t > 0.5 else P.surface))
        p.drawRoundedRect(QRectF(x, r.top() + 3, d, d), 6, 6)


class SwitchRow(QFrame):
    def __init__(self, title, sub="", icon=None):
        super().__init__()
        self.setStyleSheet("QFrame { background: transparent; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(14)
        if icon:
            box = QFrame()
            box.setFixedSize(38, 38)
            box.setStyleSheet(f"QFrame {{ background: {P.accent_soft}; border-radius: 10px; }}")
            bl = QHBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.addWidget(IconLabel(icon, P.accent, 20), 0, Qt.AlignCenter)
            lay.addWidget(box)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(lbl(title, 14, 700, P.ink, wrap=True))
        if sub:
            col.addWidget(lbl(sub, 12, 400, P.muted, wrap=True))
        lay.addLayout(col, 1)
        self.switch = Switch()
        lay.addWidget(self.switch, 0, Qt.AlignVCenter)


class BlockBar(QWidget):
    """25 pixel blocks, filled from the left - the signature meter of the app."""

    def __init__(self, c1, c2, n=25, height=18):
        super().__init__()
        self._c1, self._c2, self._n = c1, c2, n
        self._pct = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_value(self, pct):
        self._pct = max(0.0, min(100.0, float(pct or 0)))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gap = 3.0
        n = self._n
        w = (self.width() - gap * (n - 1)) / n
        on = int(round(self._pct / 100.0 * n))
        if self._pct > 0 and on == 0:
            on = 1
        hot = self._pct > 90
        p.setPen(Qt.NoPen)
        for i in range(n):
            x = i * (w + gap)
            if i < on:
                if hot:
                    col = QColor("#E10500")
                else:
                    col = mix(self._c1, self._c2, i / max(1, n - 1))
            else:
                col = QColor(P.surface3)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x, 0, w, self.height()), 2.5, 2.5)


class ContextSlider(QWidget):
    """Five pixel stops: 64K 128K 256K 512K 1M."""

    valueChanged = Signal(int)
    STOPS = [65536, 131072, 262144, 524288, 1048576]
    LABELS = ["64K", "128K", "256K", "512K", "1M"]

    def __init__(self, tokens, accent=None):
        super().__init__()
        self._accent = accent or P.accent
        self._idx = min(range(5), key=lambda i: abs(self.STOPS[i] - int(tokens)))
        self.setFixedHeight(44)
        self.setMinimumWidth(220)
        self.setCursor(Qt.ArrowCursor)
        self.setMouseTracking(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleDescription(self.label())

    def tokens(self):
        return self.STOPS[self._idx]

    def label(self):
        return self.LABELS[self._idx]

    def _pick(self, x):
        w = max(1, self.width())
        idx = int(max(0, min(4, x / w * 5)))
        self._select_stop(idx)

    def _select_stop(self, idx):
        idx = min(max(0, idx), len(self.STOPS)-1)
        if idx != self._idx:
            self._idx = idx
            self.setAccessibleDescription(self.label())
            self.update()
            self.valueChanged.emit(self.STOPS[idx])

    def keyPressEvent(self, e):
        keys = {Qt.Key_Left: self._idx-1, Qt.Key_Down: self._idx-1,
                Qt.Key_Right: self._idx+1, Qt.Key_Up: self._idx+1,
                Qt.Key_Home: 0, Qt.Key_End: len(self.STOPS)-1}
        if e.key() in keys and not e.modifiers():
            self._select_stop(keys[e.key()])
            e.accept()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._pick(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._pick(e.position().x())

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gap = 6.0
        w = (self.width() - gap * 4) / 5.0
        f = QFont()
        f.setFamilies(FONT_UI)
        f.setPixelSize(11)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        for i in range(5):
            x = i * (w + gap)
            h = 12 + i * 2.5
            r = QRectF(x, 22 - h + 8, w, h)
            filled = i <= self._idx
            p.setPen(QPen(QColor(P.ink), 1.5) if self.hasFocus() and i == self._idx else Qt.NoPen)
            p.setBrush(QColor(self._accent) if filled else QColor(P.surface3))
            p.drawRoundedRect(r, 3, 3)
            p.setPen(QColor(P.ink if i == self._idx else P.dim))
            p.drawText(QRectF(x, 30, w, 14), Qt.AlignCenter, self.LABELS[i])


class StatusDot(QWidget):
    def __init__(self, size=10):
        super().__init__()
        self.setFixedSize(size + 8, size + 8)
        self._on = False
        self._ph = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)
        self._timer.setInterval(60)

    def _sync(self):
        active = self._on and self.isVisible() and not _reduced(self)
        if active != self._timer.isActive():
            self._timer.start() if active else self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def set_online(self, on):
        changed = self._on != bool(on)
        self._on = bool(on)
        self._sync()
        if changed:
            self.update()

    def _step(self):
        if self._on:
            self._ph = (self._ph + 0.045) % 1.0
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        col = QColor(P.green if self._on else P.dim)
        if self._timer.isActive():
            halo = QColor(col)
            halo.setAlphaF(0.5 * (1 - self._ph))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            rr = 5 + self._ph * 4
            p.drawEllipse(c, rr, rr)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawEllipse(c, 4.5, 4.5)


class Banner(QFrame):
    dismissed = Signal()

    def __init__(self, text, kind="warning", action_text="", on_action=None, dismissible=True):
        super().__init__()
        fg, bg = {
            "danger": (P.red, P.red_soft), "warning": (P.amber, P.amber_soft),
            "info": (P.accent, P.accent_soft), "success": (P.green, P.green_soft),
        }.get(kind, (P.amber, P.amber_soft))
        self.setStyleSheet(f"QFrame#banner {{ background: {bg}; border: 1px solid {fg}; border-radius: 12px; }}")
        self.setObjectName("banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(12)
        lay.addWidget(IconLabel("warn" if kind in ("danger", "warning") else "info", fg, 20), 0, Qt.AlignTop)
        lay.addWidget(lbl(text, 13, 600, P.ink, wrap=True), 1)
        if action_text:
            b = Btn(action_text, "primary", compact=True)
            if on_action:
                b.clicked.connect(on_action)
            lay.addWidget(b)
        if dismissible:
            x = QPushButton()
            x.setIcon(make_icon("close", fg, 16))
            x.setFixedSize(28, 28)
            x.setCursor(Qt.ArrowCursor)
            x.setStyleSheet("QPushButton { background: transparent; border: 0; padding: 0; }"
                            f"QPushButton:hover {{ background: rgba(0,0,0,0.08); border-radius: 8px; }}")
            x.clicked.connect(self._dismiss)
            lay.addWidget(x)

    def _dismiss(self):
        self.setVisible(False)
        self.dismissed.emit()


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setVisible(False)
        self.setTextFormat(Qt.PlainText)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._anim.finished.connect(self._finish)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def _finish(self):
        if self._anim.endValue()==0.0:
            self.hide()

    def show_toast(self, text, kind="info", ms=2800):
        bar = {"success": P.green, "error": P.red, "warning": P.amber, "info": P.accent}.get(kind, P.accent)
        self.setStyleSheet(
            f"QLabel {{ background: {P.ink}; color: {P.bg}; border-left: 5px solid {bar}; border-radius: 10px; "
            f"padding: 12px 20px; font-size: 13px; font-weight: 600; }}"
        )
        self.setText(text)
        w = min(560, max(240, self.parent().width() - 80))
        self.setFixedWidth(w)
        self.adjustSize()
        self.reposition()
        self.setVisible(True)
        self.raise_()
        self._anim.stop()
        self._anim.setDuration(0 if _reduced(self) else 160)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(ms)

    def reposition(self):
        par = self.parent()
        self.move((par.width() - self.width()) // 2, par.height() - self.height() - 28)

    def _fade_out(self):
        self._anim.stop()
        self._anim.setDuration(0 if _reduced(self) else 240)
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.start()


class _Bridge(QObject):
    done = Signal(object, object)

    def __init__(self, parent, callback):
        super().__init__(parent)
        self._callback = callback
        self.done.connect(self._deliver, Qt.QueuedConnection)

    @Slot(object, object)
    def _deliver(self, res, err):
        try:
            self._callback(res, err)
        finally:
            self._callback = None
            self.deleteLater()


def run_async(parent, fn, callback):
    """Both completion and widget updates always run on the parent’s GUI thread."""
    bridge = _Bridge(parent, callback)

    def _work():
        try:
            res, err = fn(), None
        except Exception as e:  # noqa: BLE001
            res, err = None, e
        try:
            bridge.done.emit(res, err)
        except RuntimeError:
            pass

    threading.Thread(target=_work, daemon=True).start()
    return bridge
