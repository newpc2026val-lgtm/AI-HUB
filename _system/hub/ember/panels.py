# -*- coding: utf-8 -*-
"""Mistral Gateway 5 "Ember" - desktop interface (PySide6)."""

import os
import sys
import webbrowser

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QInputDialog, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QSizePolicy, QStackedWidget, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from hub_shell import HubPageScroll
from . import engine as app
from . import kit
from .i18n import get_language, set_language, t
from .kit import (
    P, Banner, BlockBar, Btn, ContextSlider, IconLabel, PixelM, Segmented, StatusDot, Switch, SwitchRow,
    Toast, app_pixmap, build_qss, clear_layout, icon_pixmap, lbl, make_card, make_icon, pill, run_async,
    fade_in, set_theme,
)

GROUPS = (("vibe", "pool.vibe", "pool.vibe_sub"), ("api", "pool.api", "pool.api_sub"))


def fmt_tokens(n):
    n = int(n or 0)
    if n >= 1_000_000:
        return "%.1fM" % (n / 1_000_000)
    if n >= 10_000:
        return "%dK" % round(n / 1000)
    if n >= 1000:
        return "%.1fK" % (n / 1000)
    return str(n)


def confirm(parent, title, text):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.PlainText)
    box.setText(text)
    box.setIcon(QMessageBox.Question)
    yes = box.addButton(t("yes"), QMessageBox.YesRole)
    no = box.addButton(t("no"), QMessageBox.NoRole)
    box.setDefaultButton(no)
    box.exec()
    return box.clickedButton() is yes


def pool_color(pool):
    return P.vibe if pool == "vibe" else P.api


def page_shell():
    scroll = HubPageScroll()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.viewport().setAutoFillBackground(False)
    host = QWidget()
    host.setObjectName("page")
    outer = QHBoxLayout(host)
    outer.setContentsMargins(28, 22, 28, 30)
    inner = QWidget()
    inner.setObjectName("page")
    inner.setMaximumWidth(1120)
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(18)
    outer.addStretch(1)
    outer.addWidget(inner, 100)
    outer.addStretch(1)
    scroll.setWidget(host)
    return scroll, lay


def page_head(title, sub="", right=None):
    w = QWidget()
    w.setObjectName("responsive-heading")
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 4, 0, 4)
    col = QVBoxLayout()
    col.setSpacing(4)
    col.addWidget(lbl(title, 30, 800, P.ink,wrap=True))
    if sub:
        col.addWidget(lbl(sub, 13, 400, P.muted, wrap=True))
    row.addLayout(col, 1)
    if right is not None:
        row.addWidget(right, 0, Qt.AlignTop)
    return w


def section(title, sub=""):
    card = make_card()
    lay = QVBoxLayout(card)
    lay.setContentsMargins(22, 18, 22, 20)
    lay.setSpacing(12)
    lay.addWidget(lbl(title, 16, 800, P.ink,wrap=True))
    if sub:
        lay.addWidget(lbl(sub, 12, 400, P.muted, wrap=True))
    return card, lay


def eyebrow(text, color=None):
    w = lbl(text.upper(), 11, 800, color or P.accent)
    w.setStyleSheet(w.styleSheet() + "QLabel { letter-spacing: 1.6px; }")
    return w


class Stripe(QWidget):
    """Five-colour Mistral ramp as a thin pixel strip under the top bar."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(3)

    def paintEvent(self, _e):
        p = QPainter(self)
        w = self.width() / 5.0
        for i, c in enumerate(kit.RAMP):
            p.fillRect(QRectF(i * w, 0, w + 1, self.height()), QColor(c))


class BarChart(QWidget):
    """Last N requests as pixel columns, coloured by wallet."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(130)
        self.rows = []

    def set_rows(self, rows):
        self.rows = list(rows)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        rows = list(reversed(self.rows[:48]))
        if not rows:
            p.setPen(QColor(P.muted))
            p.drawText(self.rect(), Qt.AlignCenter, t("act.chart_empty"))
            return
        p.setPen(QPen(QColor(P.line), 1, Qt.DashLine))
        for frac in (0.25, 0.5, 0.75):
            p.drawLine(0, int(h * frac), w, int(h * frac))
        vals = [int(r.get("prompt") or 0) + int(r.get("completion") or 0) for r in rows]
        top = max(max(vals), 1)
        n = 48
        gap = 4.0
        bw = (w - gap * (n - 1)) / n
        p.setPen(Qt.NoPen)
        off = n - len(rows)
        for i, (r, v) in enumerate(zip(rows, vals)):
            bh = max(4.0, (h - 6) * v / top)
            col = QColor(P.vibe if r.get("wallet") == "vibe" else P.api)
            p.setBrush(col)
            p.drawRoundedRect(QRectF((i + off) * (bw + gap), h - bh, bw, bh), 2.5, 2.5)


# ----------------------------------------------------------------------------- tiles

class WalletTile(QFrame):
    def __init__(self, title, pool):
        super().__init__()
        self.pool = pool
        self.setObjectName("card")
        col = pool_color(pool)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 20)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(10)
        sq = QFrame()
        sq.setFixedSize(12, 12)
        sq.setStyleSheet(f"QFrame {{ background: {col}; border-radius: 3px; border: 0; }}")
        head.addWidget(sq)
        head.addWidget(lbl(title, 14, 800, P.ink))
        head.addStretch()
        head.addWidget(pill(t("pool.vibe_tag") if pool == "vibe" else t("pool.api_tag"),
                            P.vibe_ink if pool == "vibe" else P.api_ink,
                            P.vibe_soft if pool == "vibe" else P.api_soft))
        lay.addLayout(head)
        self.big = lbl("-", 38, 800, P.ink, mono=True)
        self.small = lbl("", 13, 500, P.muted, wrap=True)
        lay.addSpacing(4)
        lay.addWidget(self.big)
        lay.addWidget(self.small)
        lay.addSpacing(6)
        self.bar = BlockBar("#FFD800" if pool == "api" else "#FF8205", "#FA500F" if pool == "vibe" else "#E09B00")
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        self.spent = lbl("", 12, 500, P.dim, mono=True)
        self.pct = lbl("", 12, 700, P.muted, mono=True)
        row.addWidget(self.spent)
        row.addStretch()
        row.addWidget(self.pct)
        lay.addLayout(row)
        self.reset = lbl("", 12, 400, P.dim)
        lay.addWidget(self.reset)
        if self.pool == "vibe":
            self.open_vibe = Btn(t("vibe.open"), "secondary", "globe", compact=True)
            self.open_vibe.clicked.connect(self._visit_vibe)
            self.open_vibe.setToolTip(t("vibe.visit"))
            lay.addWidget(self.open_vibe,0,Qt.AlignLeft)
        self.update_budget(None, waiting=True)

    def _visit_vibe(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        # Deliberate external hand-off. Never attach prompt, key, account
        # data or local paths; the signed-in provider manages its own usage.
        if not QDesktopServices.openUrl(QUrl("https://docs.mistral.ai/vibe/code/use-vibe-in-other-ides")):
            self.open_vibe.setText(t("vibe.retry"))


    def update_budget(self, node, waiting=False):
        for w in (self.big, self.bar, self.spent, self.pct, self.reset):
            w.setVisible(bool(node))
        if not node:
            # Missing data is not a measured 0% balance.
            key = "home.wallet_off" if waiting else "home.wallet_preset" if self.pool=="vibe" else "home.wallet_nodata"
            if not waiting:
                code=app.state_get().get("budget_status",0)
                if code in (401,403):
                    key="vibe.access"
                elif code and code!=200:
                    key="vibe.retry_budget"
            self.small.setText(t(key))
            return
        sym = "$" if node["currency"] == "USD" else ""
        self.big.setText("%s%.2f" % (sym, node["left"]))
        self.small.setText(t("home.remaining", sym=sym, initial="%.2f" % node["initial"]))
        self.bar.set_value(node["used_pct"])
        self.spent.setText(t("home.spent", sym=sym, spent="%.2f" % node["spent"]))
        self.pct.setText(t("home.used_pct", pct="%.2f" % node["used_pct"]))
        ra = str(node.get("reset_at") or "")[:10]
        self.reset.setText(t("home.resets", date=ra) if ra else "")


class StatTile(QFrame):
    def __init__(self, label, color=None):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(2)
        lay.addWidget(lbl(label, 12, 600, color or P.muted, wrap=True))
        self.value = lbl("0", 26, 800, P.ink, mono=True)
        lay.addWidget(self.value)

    def set(self, text):
        self.value.setText(text)


# ----------------------------------------------------------------------------- tour

class Tour(QWidget):
    def __init__(self, host, steps, goto, target_of, finished):
        super().__init__(host)
        self.host, self.steps, self.goto, self.target_of, self.finished = host, steps, goto, target_of, finished
        self.i = 0
        self.hole = QRectF()
        self.setFocusPolicy(Qt.StrongFocus)
        self.card = QFrame(self)
        self.card.setObjectName("tourcard")
        self.card.setFixedWidth(430)
        self.card.setStyleSheet(
            f"QFrame#tourcard {{ background: {P.surface}; border: 2px solid {P.accent}; border-radius: 16px; }}")
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(22, 18, 22, 18)
        cl.setSpacing(8)
        top = QHBoxLayout()
        self.step_lbl = lbl("", 11, 800, P.accent, mono=True)
        top.addWidget(self.step_lbl)
        top.addStretch()
        top.addWidget(lbl(t("tour.skip_hint"), 11, 500, P.dim))
        cl.addLayout(top)
        self.dots = []
        pr = QHBoxLayout()
        pr.setSpacing(4)
        for _ in steps:
            d = QFrame()
            d.setFixedHeight(4)
            pr.addWidget(d, 1)
            self.dots.append(d)
        cl.addLayout(pr)
        self.title = lbl("", 19, 800, P.ink, wrap=True)
        self.text = lbl("", 13, 400, P.text, wrap=True)
        cl.addWidget(self.title)
        cl.addWidget(self.text)
        self.bullets = QVBoxLayout()
        self.bullets.setSpacing(4)
        cl.addLayout(self.bullets)
        cl.addSpacing(6)
        row = QHBoxLayout()
        self.skip = Btn(t("btn.skip"), "ghost", compact=True)
        self.back = Btn(t("btn.back"), "secondary", compact=True)
        self.next = Btn(t("btn.next"), "primary", compact=True)
        self.skip.clicked.connect(lambda: self.close_tour(False))
        self.back.clicked.connect(lambda: self.go(self.i - 1))
        self.next.clicked.connect(lambda: self.go(self.i + 1))
        row.addWidget(self.skip)
        row.addStretch()
        row.addWidget(self.back)
        row.addWidget(self.next)
        cl.addLayout(row)
        self.go(0)

    def go(self, i):
        if i >= len(self.steps):
            self.close_tour(True)
            return
        self.i = max(0, i)
        st = self.steps[self.i]
        if st.get("page"):
            self.goto(st["page"])
        self.step_lbl.setText(t("tour.step_of", cur=self.i + 1, total=len(self.steps)))
        for k, d in enumerate(self.dots):
            d.setStyleSheet("QFrame { background: %s; border-radius: 2px; }" % (P.accent if k <= self.i else P.line2))
        self._animate = True
        self.title.setText(t("tour.%s.title" % st["key"]))
        self.text.setText(t("tour.%s.text" % st["key"]))
        clear_layout(self.bullets)
        for k in st.get("bullets", ()):
            self.bullets.addWidget(lbl("\u25AA  " + t(k), 12, 500, P.muted, wrap=True))
        self.back.setEnabled(self.i > 0)
        self.next.setText(t("btn.done") if self.i == len(self.steps) - 1 else t("btn.next"))
        QTimer.singleShot(60, self.relayout)

    def relayout(self):
        self.setGeometry(self.host.rect())
        st = self.steps[self.i]
        target = self.target_of(st.get("target")) if st.get("target") else None
        self.card.adjustSize()
        W, H = self.width(), self.height()
        if target is not None and target.isVisible():
            tl = target.mapTo(self.host, target.rect().topLeft())
            self.hole = QRectF(tl.x() - 8, tl.y() - 8, target.width() + 16, target.height() + 16)
        else:
            self.hole = QRectF()
        cw, ch = self.card.width(), self.card.sizeHint().height()
        if self.hole.isNull():
            x, y = (W - cw) / 2, (H - ch) / 2
        else:
            below = self.hole.bottom() + 18
            if below + ch < H - 12:
                y = below
            elif self.hole.top() - 18 - ch > 12:
                y = self.hole.top() - 18 - ch
            else:
                y = max(12, H - ch - 20)
            x = min(max(16, self.hole.center().x() - cw / 2), W - cw - 16)
        self.card.move(int(x), int(y))
        if getattr(self, "_animate", False):
            self._animate = False
            fade_in(self.card, 240, rise=10)
        self.card.raise_()
        self.update()
        self.setFocus()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRect(QRectF(self.rect()))
        if not self.hole.isNull():
            hole = QPainterPath()
            hole.addRoundedRect(self.hole, 14, 14)
            path = path.subtracted(hole)
        p.fillPath(path, QColor(12, 8, 4, 190))
        if not self.hole.isNull():
            p.setPen(QPen(QColor(P.accent), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.hole, 14, 14)

    def mousePressEvent(self, e):
        e.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_tour(False)
        elif e.key() in (Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.go(self.i + 1)
        elif e.key() == Qt.Key_Left:
            self.go(self.i - 1)

    def close_tour(self, completed):
        self.hide()
        self.deleteLater()
        self.finished(completed)


TOUR_STEPS = [
    {"key": "welcome", "page": None, "target": None, "bullets": ["tour.welcome.b1", "tour.welcome.b2"]},
    {"key": "wallets", "page": "home", "target": "wallets", "bullets": ["tour.wallets.b1"]},
    {"key": "endpoint", "page": "home", "target": "endpoint", "bullets": ["tour.endpoint.b1"]},
    {"key": "models", "page": "models", "target": "models", "bullets": ["tour.models.b1", "tour.models.b2"]},
    {"key": "glm", "page": "models", "target": "glm", "bullets": []},
    {"key": "prompts", "page": "prompts", "target": "prompts", "bullets": ["tour.prompts.b1", "tour.prompts.b2"]},
    {"key": "activity", "page": "activity", "target": "activity", "bullets": ["tour.activity.b1"]},
    {"key": "lang", "page": "settings", "target": "lang", "bullets": []},
    {"key": "key", "page": "settings", "target": "key", "bullets": ["tour.key.b1"]},
    {"key": "done", "page": None, "target": None, "bullets": ["tour.done.b1", "tour.done.b2"]},
]



from PySide6.QtWidgets import QLabel, QLayout
from PySide6.QtCore import QPoint, QSignalBlocker, QEvent

TABS = ("home","models","prompts","activity","settings")

class EmberCombo(QComboBox):
    """Draw our own chevron; Qt's native arrow disappears with styled popups."""
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(P.muted),1.65,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        x,y=self.width()-18,self.height()//2
        painter.drawLine(x-4,y-2,x,y+2)
        painter.drawLine(x,y+2,x+4,y-2)
        painter.end()


class ModelSearch(QLineEdit):
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.text():
            self.clear()
            event.accept()
            return
        super().keyPressEvent(event)


class Panel(QWidget):
    """All five Ember pages share a single stateful widget and one local engine."""
    def __init__(self, owner, parent):
        super().__init__(parent)
        self.owner=owner
        self._root=self
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(build_qss()+"""
QComboBox::down-arrow { image:none; width:0; height:0; }
QPushButton:focus { border: 1px solid #f67d15; }
QPushButton[compact="true"] { padding:6px 9px;font-size:12px; }
QFrame#seg QPushButton { padding:6px 9px; }
""")
        self._shut=False
        self._tour=None
        self._page="home"
        self._sig=self._banner_sig=self._usage_sig=self._recent_sig=None
        self._models_dirty=self._p_dirty=self._p_loading=self._narrow=False
        self._file_choices={}
        self._p_model=self._p_file=None
        self._p_baseline = ""
        self._p_version = None
        self._autosave=QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(380)
        self._autosave.timeout.connect(self._flush_prompt)
        self._tour_targets={}
        self._busy=False
        self._rendered=False
        self._last_filter="all"
        self._timer=QTimer(self)
        self._timer.setInterval(1400)
        self._timer.timeout.connect(self._tick)
        v=QVBoxLayout(self)
        v.setSizeConstraint(QLayout.SetNoConstraint)
        v.setContentsMargins(0,0,0,0)
        v.setSpacing(0)
        self._topbar=self._build_topbar()
        v.addWidget(self._topbar)
        v.addWidget(Stripe())
        self._stack=QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        v.addWidget(self._stack,1)
        self._toast=Toast(self)
        self._pages={}
        for key,builder in (("home",self._build_home),("models",self._build_models),("prompts",self._build_prompts),("activity",self._build_activity),("settings",self._build_settings)):
            page=builder()
            if key=="prompts":
                scroll=HubPageScroll()
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.NoFrame)
                scroll.setWidget(page)
                page=scroll
            self._pages[key]=page
            self._stack.addWidget(page)
        self._sync_settings_fields()
        self._tick()
        self._rendered=True

    def _build_topbar(self):
        bar=QFrame()
        bar.setObjectName("ember-bar")
        bar.setStyleSheet(f"QFrame#ember-bar {{background:{P.surface};border:none;}}")
        bar.setFixedHeight(54)
        row=QHBoxLayout(bar)
        row.setContentsMargins(16,7,16,7)
        row.setSpacing(10)
        row.addWidget(PixelM(cell=4.7,gap=1.0))
        self.brand=lbl("MistralEmber",16,800,P.ink)
        row.addWidget(self.brand)
        # Use the original page identity without duplicating Hub navigation.
        self._where=lbl(t("nav.home"),13,600,P.muted)
        row.addWidget(self._where)
        # The Hub sidebar is the single tab selector, also when detached.
        row.addStretch(1)
        self._dot=StatusDot()
        self._status_txt=lbl(t("home.offline"),12,600,P.muted)
        row.addWidget(self._dot)
        row.addWidget(self._status_txt)
        return bar

    def show_page(self,key,notify=True):
        if key not in self._pages:return
        changed=key!=self._page
        if changed and self._p_dirty:self._flush_prompt()
        self._page=key
        self._where.setText("·  "+t("nav."+key))
        if changed and key=="home":
            # Qt otherwise restores the last action button's focus and scrolls
            # the status hero away on a narrow or detached window.
            self._stack.setFocus(Qt.OtherFocusReason)
        self._stack.setCurrentWidget(self._pages[key])
        if changed and key=="home":
            self._pages[key].verticalScrollBar().setValue(0)
        if key == "models":
            if self._models_dirty:
                self._refresh_models()
            elif self._model_layout_pending:
                self._filter_models()
        if key=="prompts" and not self._p_model:self._refresh_prompt_list()
        if key=="activity":self._refresh_activity(force=True)
        if notify:self.owner.select(key)
        self._tick()

    def route_targets(self):
        from route_motion import route_groups
        active=self._pages.get(self._page)
        return route_groups(active.widget()) if active is not None else []

    def current_page(self):
        return self._page

    def showEvent(self,event):
        super().showEvent(event)
        if self._rendered and not self._shut:
            self._timer.start()
            self._tick()

    def hideEvent(self,event):
        self._timer.stop()
        if not self._shut and self._p_dirty:self._flush_prompt()
        super().hideEvent(event)

    def approve_quit(self,parent):
        """A full Hub exit differs from closing the floating frame, which only docks it."""
        if not self._p_dirty or self._flush_prompt():
            return True
        box=QMessageBox(parent)
        box.setWindowTitle("MistralEmber · "+t("prompts.unsaved_title"))
        box.setText(t("embed.quit_text"))
        box.setTextFormat(Qt.PlainText)
        box.setIcon(QMessageBox.Question)
        save=box.addButton(t("embed.quit_save"),QMessageBox.AcceptRole)
        discard=box.addButton(t("embed.quit_discard"),QMessageBox.DestructiveRole)
        cancel=box.addButton(t("embed.quit_cancel"),QMessageBox.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is discard:
            self._p_dirty=False
            return True
        if box.clickedButton() is save:
            self._save_prompt()
            return not self._p_dirty
        return False

    def restore_from(self, old):
        """Only a native theme/language change recreates controls. Keep drafts local."""
        self._file_choices=dict(old._file_choices)
        self._models_filter.setValue(old._models_filter.value(),emit=False)
        self._model_search.setText(old._model_search.text())
        self._usage_filter.setValue(old._usage_filter.value(),emit=False)
        self._models_dirty=True
        self._last_filter=old._prompt_filter.value()
        self._prompt_filter.setValue(self._last_filter,emit=False)
        if old._p_model:
            self._refresh_prompt_list()
            self._select_prompt_model(old._p_model,force=True)
            self._fill_files(old._p_file)
            if old._p_dirty:
                # Never redirect a draft to the first available file if the
                # original vanished during a theme/language change.
                if self._p_file!=old._p_file:
                    with QSignalBlocker(self._p_combo):
                        if self._p_combo.findText(old._p_file)<0:
                            self._p_combo.addItem(old._p_file)
                        self._p_combo.setCurrentText(old._p_file)
                    self._p_file=old._p_file
                self._p_baseline=old._p_baseline
                self._p_version=old._p_version
                self._update_prompt_info()
            if old._p_dirty or (old._p_version==self._p_version and old._p_file==self._p_file
                                and old._p_baseline==self._p_baseline):
                # Reparent the document itself so Ctrl+Z also survives
                # replacing the native widgets; the old panel is discarded.
                doc=old._p_edit.document()
                doc.setParent(self._p_edit)
                self._p_edit.setDocument(doc)
                self._on_prompt_edited()
            old_cursor = old._p_edit.textCursor()
            cursor = self._p_edit.textCursor()
            end = self._p_edit.document().characterCount()-1
            cursor.setPosition(min(old_cursor.anchor(), end))
            cursor.setPosition(min(old_cursor.position(), end), cursor.MoveMode.KeepAnchor)
            self._p_edit.setTextCursor(cursor)
        for field in ("_set_port","_set_wb","_set_key"):
            getattr(self,field).setText(getattr(old,field).text())
        self.show_page(old.current_page(),notify=False)
        scrolls={k:page.verticalScrollBar().value() for k,page in old._pages.items()}
        draft_scroll = old._p_edit.verticalScrollBar().value()
        row_scroll = old._p_scroll.verticalScrollBar().value()
        def restore_scroll():
            if not self._shut:
                self._p_scroll.verticalScrollBar().setValue(row_scroll)
                self._p_edit.verticalScrollBar().setValue(draft_scroll)
                for key, value in scrolls.items():
                    self._pages[key].verticalScrollBar().setValue(value)
        QTimer.singleShot(0,self,restore_scroll)

    def dispose(self):
        self._shut=True
        self._timer.stop()
        self._autosave.stop()
        self._dot.set_online(False)
        self._set_key.clear()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not self._rendered:return
        self.brand.setVisible(self.width()>525)
        self._where.setVisible(self.width()>670)
        self._hero_art.setVisible(self.width()>=935)
        self._fit_metrics()
        self._home_columns.setDirection(QHBoxLayout.TopToBottom if self.width()<890 else QHBoxLayout.LeftToRight)
        if self._tour is not None:self._tour.relayout()
        if self._toast.isVisible():self._toast.reposition()
        compact=self.width()<770
        if compact!=getattr(self,"_compact",None):
            self._compact=compact
            self._new_file_btn.setText("" if compact else t("prompts.new_file"))
            for page in self._pages.values():
                layout=page.widget().layout()
                margins=layout.contentsMargins()
                gap=16 if compact else 28
                layout.setContentsMargins(gap,margins.top(),gap,margins.bottom())
        small=self.width()<650
        for row in self._settings_rows:row.setDirection(QHBoxLayout.TopToBottom if small else QHBoxLayout.LeftToRight)
        self._model_filter_layout.setDirection(QHBoxLayout.TopToBottom if small else QHBoxLayout.LeftToRight)
        self._activity_tiles.setDirection(QHBoxLayout.TopToBottom if small else QHBoxLayout.LeftToRight)
        self._endpoint_actions.setDirection(QHBoxLayout.TopToBottom if small else QHBoxLayout.LeftToRight)
        for page in self._pages.values():
            for w in page.findChildren(QWidget,"responsive-heading"):
                w.layout().setDirection(QHBoxLayout.TopToBottom if small else QHBoxLayout.LeftToRight)
        self._model_left.setVisible(not small)
        self._compact_models.setVisible(small)
        self._wallet_row.setDirection(QHBoxLayout.TopToBottom if small else QHBoxLayout.LeftToRight)
        self._p_pool.setVisible(self.width()>=680)
        narrow=self.width()<980
        if narrow!=self._narrow:
            self._narrow=narrow
            self._model_left.setFixedWidth(220 if narrow else 270)
            self._p_enabled.setVisible(not narrow)
            self._settings_columns.setDirection(QHBoxLayout.TopToBottom if narrow else QHBoxLayout.LeftToRight)
            if self._page=="models":self._filter_models()
            else:self._model_layout_pending=True

    def _toggle_echo(self, edit):
        edit.setEchoMode(QLineEdit.Normal if edit.echoMode() == QLineEdit.Password else QLineEdit.Password)
        name = t("settings.mask" if edit.echoMode() == QLineEdit.Normal else "settings.reveal")
        self._eye.setAccessibleName(name)
        self._eye.setToolTip(name)

    def _paste_into(self, edit):
        txt = (QApplication.clipboard().text() or "").strip()
        if not txt:
            self._toast.show_toast(t("toast.clipboard_empty"), "warning")
            return
        edit.setText(txt)
        self._toast.show_toast(t("toast.pasted"), "success", 1600)

    # ---------------------------------------------------------------- home

    def _build_home(self):
        scroll, lay = page_shell()
        self._banner_box = QVBoxLayout()
        self._banner_box.setSpacing(8)
        lay.addLayout(self._banner_box)

        hero = QFrame()
        hero.setObjectName("hero")
        hero.setMinimumHeight(190)
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(26, 22, 26, 22)
        col = QVBoxLayout()
        col.setSpacing(8)
        col.addWidget(eyebrow(t("home.eyebrow"), "#FFAF56"))
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        self._hero_title = lbl(t("home.offline"), 34, 800, P.hero_ink, display=True)
        title_row.addWidget(self._hero_title)
        title_row.addStretch()
        col.addLayout(title_row)
        self._hero_sub = lbl("", 13, 500, P.hero_dim, wrap=True)
        col.addWidget(self._hero_sub)
        col.addSpacing(6)
        urow = self._endpoint_actions = QHBoxLayout()
        urow.setSpacing(10)
        self._url_box = QFrame()
        self._url_box.setObjectName("urlbox")
        self._url_box.setStyleSheet("QFrame#urlbox { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.16); border-radius: 11px; }")
        ub = QHBoxLayout(self._url_box)
        ub.setContentsMargins(14, 8, 14, 8)
        self._hero_url = lbl("", 13, 600, P.hero_ink, mono=True)
        ub.addWidget(self._hero_url)
        urow.addWidget(self._url_box)
        cpy = Btn("", "hero", "copy", compact=True)
        cpy.setAccessibleName(t("btn.copy_url"))
        cpy.setToolTip(t("btn.copy_url"))
        self._copy_url_button=cpy
        cpy.clicked.connect(self._copy_endpoint)
        urow.addWidget(cpy)
        web = Btn(t("home.web"), "hero", "globe", compact=True)
        self.web_button=web
        web.clicked.connect(self._open_web)
        urow.addWidget(web)
        self._home_stop = Btn("", "hero", "power", compact=True)
        self._home_stop.setAccessibleName(t("embed.stop"))
        self._home_stop.setToolTip(t("embed.stop"))
        self._home_stop.clicked.connect(self._stop_from_home)
        urow.addWidget(self._home_stop)
        self._setup = Btn(t("home.setup"), "primary", "settings", compact=True)
        self._setup.clicked.connect(self._home_action)
        urow.addWidget(self._setup)
        urow.addStretch()
        col.addLayout(urow)
        self._tour_targets["endpoint"] = self._url_box
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self._pill_key = pill("", P.green, P.green_soft)
        self._pill_plan = pill("", P.accent, P.accent_soft)
        self._pill_lim = pill("", P.hero_dim, "rgba(255,255,255,0.08)")
        self._pill_plan.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        self._pill_lim.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        self._wallet_row=None
        for w in (self._pill_key, self._pill_plan, self._pill_lim):
            prow.addWidget(w)
        prow.addStretch()
        col.addLayout(prow)
        hl.addLayout(col, 1)
        art = QVBoxLayout()
        art.addStretch()
        self._hero_art=PixelM(cell=23,gap=2.5)
        art.addWidget(self._hero_art,0,Qt.AlignRight)
        art.addStretch()
        hl.addLayout(art)
        lay.addWidget(hero)

        wrow = self._wallet_row = QHBoxLayout()
        wrow.setSpacing(18)
        self._w_vibe = WalletTile(t("home.vibe_wallet"), "vibe")
        self._w_api = WalletTile(t("home.api_wallet"), "api")
        wrow.addWidget(self._w_vibe, 1)
        wrow.addWidget(self._w_api, 1)
        lay.addLayout(wrow)
        self._tour_targets["wallets"] = self._w_vibe

        self._home_columns=brow = QHBoxLayout()
        brow.setSpacing(18)
        wb, wl = section(t("home.wb_title"), t("home.wb_sub"))
        self._wb_status = lbl("...", 13, 600, P.text, wrap=True)
        wl.addWidget(self._wb_status)
        self._route_summary=lbl("",12,550,P.muted,wrap=True)
        self._route_summary.setTextFormat(Qt.PlainText)
        wl.addWidget(self._route_summary)
        self._wb_path = lbl(str(app.workbuddy_models_path()), 11, 400, P.dim, wrap=True, mono=True)
        # A long Windows path stays accessible without forcing the column wide.
        self._wb_path.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self._wb_path.setToolTip(str(app.workbuddy_models_path()))
        wl.addWidget(self._wb_path)
        wbtn = QHBoxLayout()
        sync = Btn(t("btn.sync_now"), "primary", "refresh", compact=True)
        self._wb_sync=sync
        sync.clicked.connect(lambda: self._do_sync())
        wbtn.addWidget(sync)
        self._recheck_btn = Btn("", "hero", "refresh", compact=True)
        self._recheck_btn.setAccessibleName(t("parity.recheck"))
        self._recheck_btn.setToolTip(t("parity.recheck"))
        self._recheck_btn.clicked.connect(self._do_recheck)
        prow.insertWidget(prow.count()-1, self._recheck_btn)
        fo = Btn("", "ghost", "folder", compact=True)
        fo.setAccessibleName(t("settings.data_folder"))
        fo.setToolTip(t("settings.data_folder"))
        fo.clicked.connect(self._open_data_folder)
        wbtn.addWidget(fo)
        wbtn.addStretch()
        wl.addStretch()
        wl.addLayout(wbtn)
        # WorkBuddy connection is the main task, not a footnote below balances.
        lay.insertWidget(lay.indexOf(hero)+1,wb)

        rc_card, rl = section(t("home.recent"))
        self._recent_box = QVBoxLayout()
        self._recent_box.setSpacing(2)
        rl.addLayout(self._recent_box)
        rl.addStretch()
        self._open_activity = Btn(t("home.open_activity"), "secondary", "activity", compact=True)
        self._open_activity.clicked.connect(lambda: self.show_page("activity"))
        rl.addWidget(self._open_activity, 0, Qt.AlignLeft)
        brow.addWidget(rc_card, 1)
        lay.addLayout(brow)
        lay.addStretch()
        return scroll

    def _fit_metrics(self):
        # Keep the original large online status and pixel artwork, but
        # account for right-hand art and localised labels at narrow widths.
        if not self._wallet_row:return
        self._wallet_row.setDirection(QHBoxLayout.TopToBottom if self.width()<690 else QHBoxLayout.LeftToRight)
        width=self.width() - (275 if self.width()>=935 else 150)
        room=max(200,width-self._pill_key.sizeHint().width()-80)
        for widget,share in ((self._pill_plan,.43),(self._pill_lim,.57)):
            content=widget.property("fullLabel") or ""
            avail=max(75,int(room*share)-20)
            widget.setText(widget.fontMetrics().elidedText(content,Qt.ElideRight,avail))
            widget.setAccessibleName(content)
            widget.setToolTip(content)

    def _stop_from_home(self):
        # A delayed click on Stop must never start a disconnected gateway.
        if self._busy or not app.state_get()["server_ok"]:
            return
        if confirm(self, t("embed.stop"), t("revisit.stop")) and app.state_get()["server_ok"]:
            self._toggle_gateway()

    def _home_action(self):
        if self._busy or app.state_get().get("connecting"):
            return
        if app.CFG.get("api_key"):
            self._toggle_gateway()
        else:
            self._open_setup()

    def _open_setup(self):
        self.show_page("settings")
        if app.state_get().get("key_ok"):
            target = self.gateway
        elif app.gateway_state()["using_key"]:
            target = self._set_key_btn
        else:
            target = self._set_key
        target.setFocus()
        self._pages["settings"].ensureWidgetVisible(target, 12, 52)

    def _refresh_recent(self, st):
        rows = list(st.get("usage") or [])[:6]
        clear_layout(self._recent_box)
        if not rows:
            self._recent_box.addWidget(lbl(t("home.no_requests"), 13, 400, P.dim, wrap=True))
            return
        for r in rows:
            row = QHBoxLayout()
            row.setSpacing(10)
            sq = QFrame()
            sq.setFixedSize(9, 9)
            sq.setStyleSheet(f"QFrame {{ background: {pool_color(r.get('wallet', 'api'))}; border-radius: 2px; }}")
            row.addWidget(sq)
            model = lbl(str(r.get("model", "")), 13, 700, P.ink, wrap=True)
            model.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            model.setToolTip(model.text())
            row.addWidget(model, 1)
            row.addWidget(lbl("%s / %s" % (fmt_tokens(r.get("prompt")), fmt_tokens(r.get("completion"))), 12, 500, P.muted, mono=True))
            row.addWidget(lbl(str(r.get("t", ""))[-8:], 11, 400, P.dim, mono=True))
            w = QWidget()
            w.setLayout(row)
            self._recent_box.addWidget(w)

    def _refresh_banners(self, st):
        items = []
        if st.get("port_note"):
            items.append(("warning", str(st["port_note"])))
        others = st.get("other_gateways") or []
        if others:
            items.append(("info", t("banner.other_gateway", ports=", ".join(str(p) for p in others))))
        if st.get("glm54_vibe") == "blocked":
            items.append(("warning", t("banner.glm_blocked")))
        err = str(st.get("last_error") or "").strip()
        if err and st.get("glm54_vibe") != "blocked":
            items.append(("warning", err))
        key = tuple(items)
        if key == self._banner_sig:
            return
        self._banner_sig = key
        clear_layout(self._banner_box)
        for kind, text in items:
            self._banner_box.addWidget(Banner(text, kind))

    # ---------------------------------------------------------------- models

    def _build_models(self):
        scroll, lay = page_shell()
        sync = Btn(t("models.sync_btn"), "primary", "refresh")
        sync.clicked.connect(lambda: self._do_sync())
        lay.addWidget(page_head(t("models.title"), t("models.sub"), sync))
        self._tour_targets["models"] = sync
        bar = self._model_filter_layout = QHBoxLayout()
        self._models_filter = Segmented([("all", t("filter.all")), ("vibe", t("filter.vibe")), ("api", t("filter.api"))], "all")
        self._models_filter.changed.connect(self._filter_models)
        bar.addWidget(self._models_filter)
        bar.addSpacing(8)
        self._model_search = ModelSearch()
        self._model_search.setClearButtonEnabled(True)
        self._model_search.setMaxLength(120)
        self._model_search.addAction(make_icon("text-search", P.muted, 16), QLineEdit.LeadingPosition)
        self._model_search.setAccessibleName(t("models.search"))
        self._model_search.setPlaceholderText(t("models.search"))
        self._model_search.setToolTip(t("models.find"))
        self._model_search.textChanged.connect(self._filter_models)
        bar.addWidget(self._model_search, 1)
        self._find = QShortcut("Ctrl+F", scroll)
        self._find.setContext(Qt.WindowShortcut)
        self._find.activated.connect(self._focus_model_search)
        self._model_count = lbl("", 12, 600, P.muted, mono=True)
        bar.addSpacing(6)
        bar.addWidget(self._model_count)
        lay.addLayout(bar)
        self._glm_card = QFrame()
        self._glm_card.setObjectName("card")
        self._glm_lay = QHBoxLayout(self._glm_card)
        self._glm_lay.setContentsMargins(20, 14, 20, 14)
        self._glm_lay.setSpacing(14)
        lay.addWidget(self._glm_card)
        self._tour_targets["glm"] = self._glm_card
        self._model_groups = {}
        self._model_cards = {}
        self._models_dirty = True
        self._model_layout_pending = False
        self._model_snapshot = ()
        for pool, title, description in reversed(GROUPS):
            section_w = QWidget()
            section_w.setObjectName("page")
            section_l = QVBoxLayout(section_w)
            section_l.setContentsMargins(0, 0, 0, 0)
            section_l.setSpacing(10)
            tone = P.vibe_ink if pool == "vibe" else P.api_ink
            section_l.addWidget(eyebrow(t(title), tone))
            section_l.addWidget(lbl(t(description), 12, 400, P.muted, wrap=True))
            grid = QGridLayout()
            grid.setSpacing(14)
            section_l.addLayout(grid)
            lay.addWidget(section_w)
            self._model_groups[pool] = (section_w, grid)
        self._empty_models, empty = section(t("models.empty"))
        reset = Btn(t("models.reset"), "secondary", "refresh", compact=True)
        reset.clicked.connect(self._reset_model_search)
        empty.addWidget(reset, 0, Qt.AlignLeft)
        lay.addWidget(self._empty_models)
        lay.addStretch()
        self._glm_sig = None
        self._refresh_glm()
        return scroll

    def _refresh_glm(self):
        st = app.state_get().get("glm54_vibe", "unknown")
        if st == self._glm_sig:
            return
        self._glm_sig = st
        clear_layout(self._glm_lay)
        tone = {"ok": (P.green, P.green_soft, t("glm.ok_tag")), "blocked": (P.amber, P.amber_soft, t("glm.blocked_tag"))}.get(
            st, (P.accent, P.accent_soft, t("glm.unknown_tag")))
        self._glm_lay.addWidget(IconLabel("bolt", tone[0], 24), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(lbl("GLM-5.4  \u00B7  Vibe Code", 15, 800, P.ink))
        head.addWidget(pill(tone[2], tone[0], tone[1]))
        head.addStretch()
        col.addLayout(head)
        col.addWidget(lbl(t("glm.text", date=app.VIBE_GLM_CHECKED), 12, 400, P.muted, wrap=True))
        self._glm_lay.addLayout(col, 1)

    def _focus_model_search(self):
        self._model_search.setFocus()
        self._model_search.selectAll()
        self._pages["models"].ensureWidgetVisible(self._model_search, 12, 28)

    def _reset_model_search(self):
        self._models_filter.setValue("all", emit=False)
        with QSignalBlocker(self._model_search):
            self._model_search.clear()
        self._filter_models()
        self._focus_model_search()

    def _filter_models(self, *_):
        # A filter or a narrow/wide resize reflows existing widgets; no
        # expensive widget creation, disk access or API work on each keypress.
        if self._models_dirty:
            return
        terms = self._model_search.text().casefold().split()
        flt = self._models_filter.value()
        columns = 1 if self._narrow else 2
        found = 0
        for pool, (group, grid) in self._model_groups.items():
            while grid.count():
                grid.takeAt(0)
            count = 0
            for d in app.MODEL_DEFS:
                if bool(d.get("vibe")) != (pool == "vibe"):
                    continue
                haystack = (d["id"]+" "+d["label"]).casefold()
                matches = flt in ("all", pool) and all(term in haystack for term in terms)
                card = self._model_cards[d["id"]]
                if matches:
                    grid.addWidget(card, count // columns, count % columns)
                    count += 1
                card.setVisible(matches)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, int(columns == 2 and count > 1))
            group.setVisible(bool(count))
            found += count
        self._glm_card.setVisible(flt == "vibe" and not terms)
        self._model_count.setText(t("models.matches", n=found, total=len(app.MODEL_DEFS)))
        self._empty_models.setVisible(not found)
        self._model_layout_pending = False

    def _refresh_models(self):
        # Only an explicit source reload or an updated availability list
        # requires new model controls. Build the grid lazily on first visit.
        contexts = app.CFG.get("contexts") or {}
        disabled = set(app.CFG.get("disabled_models") or [])
        self._model_snapshot = tuple(app.state_get().get("models") or ())
        live = set(self._model_snapshot)
        for _group, grid in self._model_groups.values():
            while grid.count():
                grid.takeAt(0)
        for card in self._model_cards.values():
            card.hide()
            card.deleteLater()
        self._model_cards.clear()
        for d in app.MODEL_DEFS:
            pool = "vibe" if d.get("vibe") else "api"
            card = self._model_card(d, pool, contexts, disabled, live)
            card.setParent(self._model_groups[pool][0])
            self._model_cards[d["id"]] = card
        self._models_dirty = False
        self._filter_models()

    def _model_card(self, d, pool, contexts, disabled, live):
        col = pool_color(pool)
        card = make_card()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        sq = QFrame()
        sq.setFixedSize(11, 11)
        sq.setStyleSheet(f"QFrame {{ background: {col}; border-radius: 3px; }}")
        top.addWidget(sq)
        top.addWidget(lbl(d["name"], 15, 800, P.ink, wrap=True), 1)
        base_id, _ = app.split_model(d["id"])
        if d.get("vibe") and d["id"] not in live:
            status = pill(t("embed.editing"), P.vibe_ink, P.vibe_soft)
            status.setToolTip(t("embed.vibe"))
            top.addWidget(status)
        else:
            if live:
                ok = d["id"] in live
                top.addWidget(pill(t("models.key_ready") if ok else t("models.unlisted"),
                                   P.green if ok else P.amber, P.green_soft if ok else P.amber_soft, 10))
            top.addWidget(lbl(t("models.sync"), 11, 600, P.muted))
            sw = Switch(d["id"] not in disabled, accent=col)
            sw.setAccessibleName(t("models.sync_model", name=d["name"]))
            sw.setToolTip(sw.accessibleName())
            sw.toggled.connect(lambda v, mid=d["id"]: self._toggle_model(mid, v))
            top.addWidget(sw)
        lay.addLayout(top)
        lay.addWidget(lbl(d["id"], 11, 500, P.dim, mono=True))
        chips = QHBoxLayout()
        chips.setSpacing(6)
        chips.addWidget(pill(t("models.vision") if d["vision"] else t("models.text"), P.ink, P.surface2, 10))
        chips.addWidget(pill(t("models.tools"), P.ink, P.surface2, 10))
        efforts=pill(" / ".join(d["efforts"]),P.muted,P.surface2,10)
        efforts.setWordWrap(True)
        chips.addWidget(efforts)
        chips.addStretch()
        lay.addLayout(chips)
        lay.addSpacing(4)
        cr = QHBoxLayout()
        cr.addWidget(lbl(t("models.context"), 12, 600, P.muted))
        cr.addStretch()
        cur = int(contexts.get(d["id"], d["context"]))
        slider = ContextSlider(cur, accent=col)
        slider.setAccessibleName(t("models.window", name=d["label"]))
        val = pill(t("models.tokens", label=slider.label()), P.ink, P.surface3, 11)
        cr.addWidget(val)
        lay.addLayout(cr)
        lay.addWidget(slider)

        def on_slide(tokens, mid=d["id"], v=val, s=slider, name=d["label"]):
            v.setText(t("models.tokens", label=s.label()))
            self._set_context(mid, tokens, name, s.label())

        slider.valueChanged.connect(on_slide)
        return card

    def _toggle_model(self, mid, enabled):
        disabled = set(app.CFG.get("disabled_models") or [])
        (disabled.discard if enabled else disabled.add)(mid)
        app.CFG["disabled_models"] = sorted(disabled)

        app.save_config(app.CFG)
        app.sync_approved()
        self._toast.show_toast(t("toast.model_enabled_short" if enabled else "toast.model_disabled_short", model=mid),"info")

    def _set_context(self, mid, tokens, name, label):
        app.CFG.setdefault("contexts", {})[mid]=int(tokens)
        app.save_config(app.CFG)
        if not app.MODEL_BY_ID[mid]["vibe"] or mid in app.state_get().get("models",()):
            app.sync_approved()
        self._toast.show_toast(t("toast.ctx_set",name=name,label=label),"info")

    def _build_prompts(self):
        page = QWidget()
        page.setObjectName("page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 22, 28, 24)
        outer.setSpacing(14)
        outer.addWidget(page_head(t("prompts.title"), t("prompts.sub")))
        body = self._prompt_columns = QHBoxLayout()
        body.setSpacing(16)

        left = make_card()
        self._model_left=left
        left.setFixedWidth(270)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(14, 14, 14, 14)
        lv.setSpacing(8)
        self._prompt_filter = Segmented([("all", t("filter.all")), ("vibe", t("filter.vibe")), ("api", t("filter.api"))], "all")
        self._prompt_filter.changed.connect(self._filter_prompt)
        lv.addWidget(self._prompt_filter)
        self._p_scroll = sc = HubPageScroll()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.viewport().setAutoFillBackground(False)
        host = QWidget()
        host.setObjectName("page")
        self._plist = QVBoxLayout(host)
        self._plist.setContentsMargins(0, 0, 4, 0)
        self._plist.setSpacing(4)
        sc.setWidget(host)
        lv.addWidget(sc, 1)
        body.addWidget(left)
        self._tour_targets["prompts"] = left

        right = make_card()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(22, 18, 22, 18)
        rv.setSpacing(10)
        self._compact_models=EmberCombo()
        self._compact_models.setAccessibleName(t("new724.choose"))
        for d in app.MODEL_DEFS:self._compact_models.addItem(d["label"],d["id"])
        self._compact_models.activated.connect(lambda i:self._select_prompt_model(self._compact_models.itemData(i)))
        self._compact_models.hide()
        rv.addWidget(self._compact_models)
        head = QHBoxLayout()
        head.setSpacing(10)
        self._p_title = lbl("", 15, 800, P.ink,wrap=True)
        head.addWidget(self._p_title, 1)
        self._p_pool = pill("", P.vibe_ink, P.vibe_soft)
        head.addWidget(self._p_pool)
        self._p_enabled = lbl(t("prompts.enabled"), 12, 600, P.muted)
        head.addWidget(self._p_enabled)
        self._p_switch = Switch(True)
        self._p_switch.setAccessibleName(t("prompts.enabled"))
        self._p_switch.setToolTip(t("prompts.enabled"))
        self._p_switch.toggled.connect(self._set_prompt_enabled)
        head.addWidget(self._p_switch)
        rv.addLayout(head)
        mode_row = QHBoxLayout()
        self._p_mode = Segmented([("first_turn", t("prompts.mode_first")), ("always", t("prompts.mode_always"))], "first_turn")
        self._p_mode.changed.connect(self._set_prompt_mode)
        mode_row.addWidget(self._p_mode)
        mode_row.addStretch()
        rv.addLayout(mode_row)
        frow = QHBoxLayout()
        frow.setSpacing(8)
        self._p_combo = EmberCombo()
        self._p_combo.setAccessibleName(t("prompts.select"))
        self._p_combo.setMinimumWidth(124)
        self._p_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self._p_combo.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self._p_combo.activated.connect(self._on_file_selected)
        frow.addWidget(self._p_combo,1)
        nb = Btn(t("prompts.new_file"), "secondary", "plus", compact=True)
        nb.setAccessibleName(t("prompts.new_file"))
        nb.setToolTip(t("prompts.new_file"))
        self._new_file_btn = nb
        nb.clicked.connect(self._new_prompt_file)
        frow.addWidget(nb)
        ob = Btn("", "ghost", "folder", compact=True)
        ob.setToolTip(t("btn.open_folder"))
        ob.setAccessibleName(t("btn.open_folder"))
        ob.clicked.connect(self._open_agent_folder)
        frow.addWidget(ob)
        self._refresh_files = Btn("", "ghost", "refresh", compact=True)
        self._refresh_files.setAccessibleName(t("revisit.refresh"))
        self._refresh_files.setToolTip(t("revisit.refresh") + " · F5")
        self._refresh_files.clicked.connect(self._refresh_prompt_files)
        frow.addWidget(self._refresh_files)
        rv.addLayout(frow)
        self._tour_targets["prompts_files"] = self._p_combo
        self._p_edit = QPlainTextEdit()
        self._p_edit.setAccessibleName(t("prompts.edit"))
        self._p_edit.setTabStopDistance(28)
        self._p_edit.textChanged.connect(self._on_prompt_edited)
        rv.addWidget(self._p_edit, 1)
        foot = QHBoxLayout()
        self._p_info = lbl("", 11, 400, P.dim, mono=True)
        foot.addWidget(self._p_info, 1)
        self._p_dirty_lbl = lbl(t("new724.local"),11,600,P.muted,wrap=True)
        self._p_dirty_lbl.setAccessibleName(t("new724.local"))
        foot.addWidget(self._p_dirty_lbl)
        self._p_retry=Btn(t("new724.review"),"secondary","refresh",compact=True)
        self._p_retry.clicked.connect(self._save_prompt)
        self._p_retry.hide()
        foot.addWidget(self._p_retry)
        self._reload_shortcut = QShortcut("F5", self._p_edit)
        self._reload_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._reload_shortcut.activated.connect(self._refresh_prompt_files)
        self._save_shortcut=QShortcut("Ctrl+S",self._p_edit)
        self._save_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._save_shortcut.activated.connect(lambda: self._save_prompt() if self._p_dirty else None)
        rv.addLayout(foot)
        body.addWidget(right, 1)
        outer.addLayout(body, 1)
        self._p_rows = {}
        self._p_subtitles = {}
        return page

    def _filter_prompt(self,new):
        if self._p_dirty and self._p_model not in [v["id"] for v in self._prompt_models()] and not self._discard_prompt_ok():
            self._prompt_filter.setValue(self._last_filter,emit=False)
            return
        self._last_filter=new
        self._refresh_prompt_list()

    def _prompt_models(self):
        flt = self._prompt_filter.value()
        return [d for d in app.MODEL_DEFS if flt == "all" or (flt == "vibe") == bool(d.get("vibe"))]

    def _refresh_prompt_list(self):
        clear_layout(self._plist)
        self._p_rows = {}
        self._p_subtitles = {}
        first = None
        for d in self._prompt_models():
            b = QPushButton()
            b.setCheckable(True)
            b.setCursor(Qt.ArrowCursor)
            b.setMinimumHeight(54)
            b.setAccessibleName(d["label"])
            b.setToolTip(d["label"])
            b.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 11px; text-align: left; }}"
                f"QPushButton:hover {{ background: {P.surface2}; }}"
                f"QPushButton:checked {{ background: {P.accent_soft}; border-color: {P.accent}; }}")
            hl = QHBoxLayout(b)
            hl.setContentsMargins(10, 6, 8, 6)
            hl.setSpacing(6)
            sq = QFrame()
            sq.setFixedSize(9, 9)
            sq.setStyleSheet(f"QFrame {{ background: {pool_color('vibe' if d.get('vibe') else 'api')}; border-radius: 2px; }}")
            sq.setAttribute(Qt.WA_TransparentForMouseEvents)
            hl.addWidget(sq)
            col = QVBoxLayout()
            col.setSpacing(0)
            n1 = lbl(d["name"], 13, 700, P.ink, wrap=True)
            n2 = lbl("", 11, 500, P.muted, wrap=True)
            self._p_subtitles[d["id"]] = n2
            self._refresh_prompt_row(d["id"])
            for w in (n1, n2):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
            col.addWidget(n1)
            col.addWidget(n2)
            hl.addLayout(col, 1)
            b.clicked.connect(lambda _=False, mid=d["id"]: self._select_prompt_model(mid))
            self._plist.addWidget(b)
            self._p_rows[d["id"]] = b
            first = first or d["id"]
        self._plist.addStretch()
        mids = [d["id"] for d in self._prompt_models()]
        target = self._p_model if self._p_model in mids else first
        if target:
            self._select_prompt_model(target, force=True)

    def _refresh_prompt_row(self, mid):
        if mid not in self._p_subtitles:
            return
        files = app.list_prompt_files(mid)
        enabled = app.get_agent_state().get(mid, {}).get("enabled", True)
        tag = "Vibe" if app.MODEL_BY_ID[mid].get("vibe") else "API"
        detail = t("prompts.files_n", n=len(files)) if files else t("prompts.no_files_short")
        if not enabled:
            detail = t("prompts.off")
        self._p_subtitles[mid].setText(f"{tag}  ·  {detail}")

    def _discard_prompt_ok(self):
        return not self._p_dirty or self._flush_prompt()

    def _save_state(self, key):
        self._p_dirty_lbl.setText(t("new724."+key))
        self._p_dirty_lbl.setAccessibleName(self._p_dirty_lbl.text())
        warn=key in ("conflict","failed")
        self._p_dirty_lbl.setStyleSheet(f"color: {P.amber if warn else P.muted};font-size:11px;font-weight:600;")
        self._p_retry.setVisible(warn)

    def _select_prompt_model(self, mid, force=False):
        if mid != self._p_model and not self._discard_prompt_ok():
            self._compact_models.setCurrentIndex(self._compact_models.findData(self._p_model))
            if self._p_model in self._p_rows:
                self._p_rows[self._p_model].setChecked(True)
            if mid in self._p_rows and mid != self._p_model:
                self._p_rows[mid].setChecked(False)
            return
        if mid==self._p_model and (self._p_dirty or not force):
            if mid in self._p_rows:self._p_rows[mid].setChecked(True)
            return
        self._p_model = mid
        self._compact_models.setCurrentIndex(self._compact_models.findData(mid))
        for k, b in self._p_rows.items():
            b.setChecked(k == mid)
        d = app.MODEL_BY_ID[mid]
        self._p_title.setText(d["name"])
        pool = "vibe" if d.get("vibe") else "api"
        self._p_pool.setText(t("pool.vibe_tag") if pool == "vibe" else t("pool.api_tag"))
        self._p_pool.setStyleSheet(
            f"QLabel {{ color: {P.vibe_ink if pool == 'vibe' else P.api_ink}; background: {P.vibe_soft if pool == 'vibe' else P.api_soft}; "
            f"border-radius: 9px; padding: 3px 10px; font-size: 11px; font-weight: 700; }}")
        st = app.get_agent_state().get(mid) or {}
        self._p_switch.setChecked(st.get("enabled", True), animate=False)
        self._p_mode.setValue(st.get("mode", "first_turn"))
        self._fill_files(select=None)

    def _refresh_prompt_files(self):
        # Discover files added in the original folder. Never touch the current
        # QTextDocument: even a clean editor may have a pending redo operation.
        if not self._p_model:
            return
        try:
            names = [f["name"] for f in app.list_prompt_files(self._p_model)]
        except (ValueError, OSError):
            self._toast.show_toast(t("embed.file"), "error")
            return
        if app.EDITOR_FILE not in names:
            names.insert(0, app.EDITOR_FILE)
        if self._p_file and self._p_file not in names:
            names.append(self._p_file)
        self._p_combo.blockSignals(True)
        try:
            self._p_combo.clear()
            self._p_combo.addItems(names)
            self._p_combo.setCurrentText(self._p_file or app.EDITOR_FILE)
        finally:
            self._p_combo.blockSignals(False)

    def _fill_files(self, select=None):
        mid = self._p_model
        names = [f["name"] for f in app.list_prompt_files(mid)]
        if app.EDITOR_FILE not in names:
            names.insert(0, app.EDITOR_FILE)
        self._p_combo.blockSignals(True)
        self._p_combo.clear()
        self._p_combo.addItems(names)
        previous=self._file_choices.get(mid)
        pick=select if select in names else (previous if previous in names else app.EDITOR_FILE)
        self._p_combo.setCurrentText(pick)
        self._p_combo.blockSignals(False)
        self._load_prompt(pick)

    def _prompt_version(self, name):
        path = app.prompt_path(self._p_model,name)
        try:
            st = path.lstat()
        except FileNotFoundError:
            return None
        if not app._is_prompt_file(path):
            raise ValueError(t("embed.file"))
        return st.st_ino, st.st_size, st.st_mtime_ns

    def _load_prompt(self, name):
        self._p_file = name
        self._file_choices[self._p_model]=name
        self._p_combo.setToolTip(name)
        self._p_loading = True
        try:
            self._p_version = self._prompt_version(name)
            path = app.prompt_path(self._p_model,name)
            self._p_baseline = app.read_text_file(path).replace("\r\n", "\n") if self._p_version is not None else ""
        except (ValueError, OSError):
            self._p_version = None
            self._p_baseline = ""
            self._toast.show_toast(t("embed.file"), "error")
        self._p_edit.setPlainText(self._p_baseline)
        self._p_edit.setPlaceholderText(t("prompts.editor_ph", model=self._p_model))
        self._p_loading = False
        self._p_dirty = False
        self._autosave.stop()
        self._save_state("local")
        self._update_prompt_info()

    def _update_prompt_info(self):
        files = app.list_prompt_files(self._p_model)
        size = sum(f["size"] for f in files)
        self._p_info.setText(t("prompts.folder_info", n=len(files), size=size, path="").rstrip(" ·"))
        self._p_info.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        target = app.prompt_path(self._p_model,self._p_file or app.EDITOR_FILE)
        self._p_info.setToolTip(str(target.parent))
        if target.parent != app.agent_dir(self._p_model):
            self._p_info.setText(t("parity.source_prompt"))
            self._p_combo.setToolTip(t("parity.source_prompt")+"\n"+str(target))
        else:
            self._p_combo.setToolTip(str(target))

    def _on_prompt_edited(self):
        if self._p_loading:
            return
        self._p_dirty = self._p_edit.toPlainText() != self._p_baseline
        if self._p_dirty:
            self._save_state("pending")
            self._autosave.start()
        else:
            self._autosave.stop()
            self._save_state("local")

    def _on_file_selected(self, _idx):
        name = self._p_combo.currentText()
        if name == self._p_file:
            return
        if not self._discard_prompt_ok():
            self._p_combo.setCurrentText(self._p_file)
            return
        self._load_prompt(name)

    def _save_prompt(self, _clicked=False):
        return self._flush_prompt(interactive=True)

    def _flush_prompt(self, interactive=False):
        if self._shut or not self._p_dirty:
            return not self._p_dirty
        self._autosave.stop()
        # The combo's current selection may already point at the *next* file.
        mid, name = self._p_model, self._p_file
        if not mid or not name:
            self._save_state("failed")
            return False
        text=self._p_edit.toPlainText()
        try:
            version=self._prompt_version(name)
            if version!=self._p_version:
                if not interactive or not confirm(self,t("prompts.unsaved_title"),t("prompts.changed")):
                    self._save_state("conflict")
                    return False
            def unchanged():
                return self._p_model==mid and self._p_file==name and self._prompt_version(name)==version
            app.save_prompt_file(mid,name,text,before_replace=unchanged)
            self._p_version=self._prompt_version(name)
        except FileExistsError:
            self._save_state("conflict")
            return False
        except (ValueError,OSError):
            self._save_state("failed")
            return False
        self._p_baseline=text
        self._p_edit.document().setModified(False)
        self._p_dirty=False
        self._save_state("saved")
        self._refresh_prompt_row(mid)
        self._update_prompt_info()
        return True

    def _new_prompt_file(self):
        if not self._p_model:
            return
        box = QInputDialog(self)
        box.setWindowTitle(t("prompts.new_title"))
        box.setLabelText(t("prompts.new_label"))
        box.setOkButtonText(t("btn.save"))
        box.setCancelButtonText(t("btn.cancel"))
        if box.exec() != QInputDialog.Accepted or not box.textValue().strip():
            return
        try:
            name=app._safe_prompt_name(box.textValue())
            if app.prompt_path(self._p_model,name).exists():
                self._toast.show_toast(t("embed.exists"),"warning")
                return
            # Cancellation, duplicate names and write errors must leave the
            # previous editor dirty. Mark it clean only once its replacement
            # loads successfully, not when the new-file dialogue opens.
            if not self._discard_prompt_ok():
                return
            path = app.save_prompt_file(self._p_model, name, "", create_only=True)
        except FileExistsError:
            self._toast.show_toast(t("embed.exists"),"warning")
            return
        except (ValueError,OSError):
            self._toast.show_toast(t("embed.file"),"error")
            return
        self._fill_files(select=path.name)
        self._refresh_prompt_row(self._p_model)
        self._toast.show_toast(t("prompts.created_toast", name=path.name, model=self._p_model), "success")

    def _set_prompt_mode(self, mode):
        if not self._p_model:
            return
        app.set_agent_state(self._p_model, mode=mode)
        self._toast.show_toast(t("prompts.mode_toast_" + ("always" if mode == "always" else "first"), model=self._p_model), "info")

    def _set_prompt_enabled(self, on):
        if not self._p_model:
            return
        app.set_agent_state(self._p_model, enabled=on)
        self._toast.show_toast(t("prompts.enabled_toast" if on else "prompts.disabled_toast", model=self._p_model), "info")
        self._refresh_prompt_row(self._p_model)

    def _open_agent_folder(self):
        if not self._p_model:
            return
        try:
            d = app.prompt_path(self._p_model,self._p_file or app.EDITOR_FILE).parent
            if d == app.agent_dir(self._p_model):
                d.mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))
        except Exception as e:  # noqa: BLE001
            self._toast.show_toast(t("toast.open_folder_err", msg=str(e)), "error")

    # ---------------------------------------------------------------- activity

    def _build_activity(self):
        scroll, lay = page_shell()
        clr = Btn(t("act.clear"), "secondary", "trash", compact=True)
        self._original_history=Btn(t("parity.show_original"),"secondary","refresh",compact=True)
        self._original_history.clicked.connect(self._restore_usage)
        clr.clicked.connect(self._clear_usage)
        lay.addWidget(page_head(t("act.title"), t("act.sub"), clr))
        fr=QHBoxLayout()
        self._usage_filter=Segmented([("all", t("filter.all")), ("vibe","Vibe"), ("api","API")], "all")
        self._usage_filter.changed.connect(lambda _v:self._refresh_activity(force=True))
        fr.addWidget(self._usage_filter)
        fr.addStretch()
        lay.addLayout(fr)
        lay.addWidget(self._original_history,0,Qt.AlignLeft)
        self._original_history.setVisible(bool(app.CFG.get("history_cutoff_ns") and app.gateway_folder()))
        tiles = self._activity_tiles = QHBoxLayout()
        tiles.setSpacing(14)
        self._t_req = StatTile(t("act.requests"), P.accent_ink)
        self._t_in = StatTile(t("act.input"))
        self._t_out = StatTile(t("act.output"))
        self._t_cached = StatTile(t("act.cached"))
        for w in (self._t_req, self._t_in, self._t_out, self._t_cached):
            tiles.addWidget(w, 1)
        lay.addLayout(tiles)
        cc, cl = section(t("act.chart"), t("act.chart_sub"))
        self._chart = BarChart()
        cl.addWidget(self._chart)
        lay.addWidget(cc)
        tc, tl = section(t("act.history"))
        self._table = QTableWidget(0, 8)
        self._table.setHorizontalHeaderLabels([t(k) for k in (
            "th.time", "th.model", "th.wallet", "th.effort", "th.input", "th.output", "th.cached", "th.latency")])
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setShowGrid(False)
        self._table.setWordWrap(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        hh = self._table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setMinimumHeight(320)
        self._table.setAccessibleName(t("act.history"))
        self._table_empty = lbl(t("act.chart_empty"), 13, 500, P.muted)
        tl.addWidget(self._table_empty)
        tl.addWidget(self._table)
        lay.addWidget(tc)
        self._tour_targets["activity"] = self._usage_filter
        lay.addStretch()
        return scroll

    def _refresh_activity(self, force=False):
        st = app.state_get()
        flt = self._usage_filter.value()
        tot = st["by_wallet"].get(flt,st["totals"])
        sig = (flt, st["usage_revision"], tot["requests"], tot["prompt"], tot["completion"], tot["cached"])
        if not force and sig == self._usage_sig:
            return
        self._usage_sig = sig
        self._t_req.set(f"{tot['requests']:,}")
        self._t_in.set(fmt_tokens(tot["prompt"]))
        self._t_out.set(fmt_tokens(tot["completion"]))
        self._t_cached.set(fmt_tokens(tot["cached"]))
        rows = [r for r in st["usage"] if flt == "all" or r.get("wallet", "api") == flt][:150]
        self._chart.set_rows(rows)
        tb = self._table
        tb.setVisible(bool(rows))
        self._table_empty.setVisible(not rows)
        tb.setUpdatesEnabled(False)
        tb.setRowCount(len(rows))
        for i, r in enumerate(rows):
            wallet = r.get("wallet", "api")
            vals = [str(r.get("t", "")), r.get("model", ""), wallet.upper(), r.get("effort") or "\u2014",
                    fmt_tokens(r.get("prompt")), fmt_tokens(r.get("completion")), fmt_tokens(r.get("cached")),
                    "%d ms" % int(r.get("ms") or 0)]
            for c, txt in enumerate(vals):
                it = QTableWidgetItem(str(txt))
                it.setToolTip(str(txt))
                if c == 2:
                    it.setForeground(QColor(P.vibe_ink if wallet == "vibe" else P.api_ink))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                elif c >= 4:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                tb.setItem(i, c, it)
        tb.setUpdatesEnabled(True)

    def _restore_usage(self):
        app.CFG["history_cutoff_ns"]=0
        app.save_config(app.CFG)
        app.load_usage_history()
        self._original_history.hide()
        self._refresh_activity(force=True)
        self._tick()

    def _clear_usage(self):
        if not confirm(self, t("act.confirm_title"), t("parity.clear")):
            return
        try:
            app.clear_usage_history()
        except (ValueError,OSError):
            self._toast.show_toast(t("embed.error"),"error")
            return
        self._original_history.setVisible(bool(app.CFG.get("history_cutoff_ns") and app.gateway_folder()))
        self._refresh_activity(force=True)
        self._toast.show_toast(t("act.cleared"), "info")

    # ---------------------------------------------------------------- settings

    def _build_settings(self):
        scroll, lay = page_shell()
        lay.addWidget(page_head(t("settings.title"), t("settings.sub")))
        self._settings_rows=[]
        self._settings_columns=cols = QHBoxLayout()
        cols.setSpacing(18)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(18)
        right.setSpacing(18)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        lay.addLayout(cols)

        c, cl = section(t("settings.appearance"), t("settings.appearance_sub"))
        self._theme_seg = Segmented([("light", t("theme.light")), ("dark", t("theme.dark")), ("system", t("theme.system"))],
                                    str(app.CFG.get("theme") or "light"))
        self._theme_seg.changed.connect(self._do_theme)
        cl.addWidget(self._theme_seg, 0, Qt.AlignLeft)
        cl.addSpacing(4)
        cl.addWidget(lbl(t("settings.language"), 14, 800, P.ink))
        cl.addWidget(lbl(t("settings.language_sub"), 12, 400, P.muted, wrap=True))
        self._lang_seg = Segmented([("auto", t("lang.auto")), ("uk", "\u0423\u043A\u0440\u0430\u0457\u043D\u0441\u044C\u043A\u0430"), ("en", "English")],
                                   str(app.CFG.get("language") or "auto"))
        self._lang_seg.changed.connect(self._do_language)
        cl.addWidget(self._lang_seg, 0, Qt.AlignLeft)
        self._tour_targets["lang"] = c
        left.addWidget(c)


        c,cl=section(t("parity.connection"))
        def switch(pref,icon,fn):
            row=SwitchRow(t("parity."+pref),t("parity."+pref+"_sub"),icon=icon)
            row.switch.setAccessibleName(t("parity."+pref))
            row.switch.toggled.connect(fn)
            cl.addWidget(row)
            return row
        self._auto_row=switch("launch","power",self._do_autostart)
        self._sync_row=switch("sync","refresh",self._do_sync_toggle)
        self._tray_row=switch("tray","minimize",self._do_tray)
        self._tray_row.setVisible(bool(getattr(getattr(self.owner,"window",None),"tray",None)))
        if getattr(self.owner, "_primary", False):
            cl.addWidget(lbl(t("parity.system_start_sub"),12,400,P.muted,wrap=True))
            startup=Btn(t("parity.system_open"),"secondary","folder",compact=True)
            startup.clicked.connect(self._show_windows_startup)
            cl.addWidget(startup,0,Qt.AlignLeft)
        left.addWidget(c)

        c, cl = section(t("settings.data_folder"), t("settings.data_folder_sub", path=app.DATA_DIR.name))
        c.setToolTip(str(app.DATA_DIR))
        dr = QHBoxLayout()
        self._settings_rows.append(dr)
        dr.setSpacing(8)
        b1 = Btn(t("btn.open_folder"), "secondary", "folder", compact=True)
        b1.clicked.connect(self._open_data_folder)
        b2 = Btn(t("settings.replay_tour"), "ghost", "play", compact=True)
        b2.clicked.connect(self.show_tour)
        dr.addWidget(b1)
        dr.addWidget(b2)
        dr.addStretch()
        cl.addLayout(dr)
        self._source_open = Btn(t("parity.source_folder"),"secondary","folder",compact=True)
        self._source_open.clicked.connect(self._open_original)
        self._source_explainer=lbl(t("parity.source_data"),12,400,P.muted,wrap=True)
        cl.addWidget(self._source_explainer)
        cl.addWidget(self._source_open,0,Qt.AlignLeft)
        left.addWidget(c)
        left.addStretch()

        c, cl = section(t("settings.apikey"), t("settings.apikey_sub"))
        self._source_info=lbl("",12,600,P.text,wrap=True)
        self._source_info.setTextFormat(Qt.PlainText)
        cl.addWidget(self._source_info)
        self._source_action=Btn(t("source.reload"),"secondary","refresh",compact=True)
        self._source_action.clicked.connect(self._source_pressed)
        cl.addWidget(self._source_action,0,Qt.AlignLeft)
        kr = QHBoxLayout()
        kr.setSpacing(8)
        self._set_key = QLineEdit()
        self._set_key.setProperty("mono", True)
        self._set_key.setEchoMode(QLineEdit.Password)
        self._set_key.setPlaceholderText(t("settings.key_ph"))
        self._set_key.setAccessibleName(t("settings.apikey"))
        kr.addWidget(self._set_key, 1)
        eye = Btn("", "secondary", "eye", compact=True)
        self._eye = eye
        eye.setAccessibleName(t("settings.reveal"))
        eye.setToolTip(t("settings.reveal"))
        eye.clicked.connect(lambda: self._toggle_echo(self._set_key))
        kr.addWidget(eye)
        pa = Btn("", "secondary", "paste", compact=True)
        pa.setToolTip(t("btn.paste"))
        pa.setAccessibleName(t("btn.paste"))
        pa.clicked.connect(lambda: self._paste_into(self._set_key))
        kr.addWidget(pa)
        cl.addLayout(kr)
        self._remember_row=SwitchRow(t("parity.remember"),t("parity.remember_sub"),icon="key")
        self._remember_row.switch.setAccessibleName(t("parity.remember"))
        self._remember_row.setVisible(False)
        self._set_key.textChanged.connect(lambda txt:self._remember_row.setVisible(
            bool(txt.strip()) and bool(getattr(self.owner,"_primary",False))))
        cl.addWidget(self._remember_row)
        self._set_key_btn = Btn(t("settings.save_test"), "primary", "check", compact=True)
        self._set_key_btn.clicked.connect(self._do_save_key)
        self._set_key.returnPressed.connect(lambda:self._do_save_key() if self._set_key_btn.isVisible() else None)
        self._set_key.textChanged.connect(lambda _:self._key_actions() if self._rendered else None)
        cl.addWidget(self._set_key_btn, 0, Qt.AlignLeft)
        self._key_help=Btn(t("parity.key_help"),"ghost","globe",compact=True)
        self._key_help.clicked.connect(self._show_key_help)
        cl.addWidget(self._key_help,0,Qt.AlignLeft)
        cmd=QHBoxLayout()
        self._settings_rows.append(cmd)
        self.gateway=Btn(t("embed.start"),"secondary","power",compact=True)
        self.gateway.clicked.connect(self._toggle_gateway)
        self.local_key=Btn(t("embed.key_local"),"ghost","copy",compact=True)
        self.local_key.clicked.connect(self._token_copy)
        cmd.addWidget(self.gateway)
        cmd.addWidget(self.local_key)
        cmd.addStretch()
        cl.addLayout(cmd)
        self._tour_targets["key"] = c
        right.addWidget(c)

        c, cl = section(t("settings.port"), t("settings.port_sub"))
        pr = QHBoxLayout()
        self._settings_rows.append(pr)
        pr.setSpacing(8)
        self._set_port = QLineEdit()
        self._set_port.setProperty("mono", True)
        self._set_port.setFixedWidth(130)
        self._set_port.setAccessibleName(t("settings.port"))
        pr.addWidget(self._set_port)
        self._set_port_btn = Btn(t("settings.apply_restart"), "primary", "refresh", compact=True)
        self._set_port_btn.clicked.connect(self._do_apply_port)
        pr.addWidget(self._set_port_btn)
        pr.addStretch()
        cl.addLayout(pr)
        right.addWidget(c)

        c, cl = section(t("settings.wb_path"), t("settings.wb_path_sub"))
        self._set_wb = QLineEdit()
        self._set_wb.setProperty("mono", True)
        self._set_wb.setPlaceholderText(t("settings.wb_ph"))
        self._set_wb.setAccessibleName(t("settings.wb_path"))
        cl.addWidget(self._set_wb)
        self._source_wb=Btn(t("revisit.wb_hint"),"secondary","folder",compact=True)
        self._source_wb.clicked.connect(self._fill_original_wb)
        cl.addWidget(self._source_wb,0,Qt.AlignLeft)
        wr = QHBoxLayout()
        self._settings_rows.append(wr)
        wr.setSpacing(8)
        br = Btn(t("btn.browse"), "secondary", "folder", compact=True)
        br.clicked.connect(self._browse_wb)
        au = Btn(t("btn.auto_detect"), "ghost", compact=True)
        au.clicked.connect(self._reset_wb)
        cs = Btn(t("btn.create_sync"), "secondary", "refresh", compact=True)
        cs.clicked.connect(lambda: self._do_sync(create=True))
        for w in (br, au, cs):
            wr.addWidget(w)
        wr.addStretch()
        cl.addLayout(wr)
        right.addWidget(c)

        c, cl = section(t("settings.danger"))
        dr = QHBoxLayout()
        self._settings_rows.append(dr)
        dr.setSpacing(8)
        rm = Btn(t("settings.remove_wb"), "danger", "trash", compact=True)
        rm.clicked.connect(self._do_remove_wb)
        rk = Btn(t("settings.reset_key"), "danger", "key", compact=True)
        rk.clicked.connect(self._do_reset_key)
        dr.addWidget(rm)
        dr.addWidget(rk)
        dr.addStretch()
        cl.addLayout(dr)
        right.addWidget(c)
        right.addStretch()
        lay.addStretch()
        return scroll


    def _show_key_help(self):
        # Open only on a user click. No key, prompt or local information is sent.
        if getattr(self.owner,"_primary",False):
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            if not QDesktopServices.openUrl(QUrl("https://docs.mistral.ai/admin/identity-access/api-keys")):
                self._toast.show_toast(t("embed.error"),"warning")

    def _show_windows_startup(self):
        if not getattr(self.owner,"_primary",False):
            return
        try:
            import ctypes
            buf=ctypes.create_unicode_buffer(32768)
            if ctypes.windll.shell32.SHGetFolderPathW(None,7,None,0,buf) or not os.path.isdir(buf.value):
                raise OSError()
            os.startfile(buf.value)
        except Exception:
            self._toast.show_toast(t("embed.error"),"error")

    def _open_original(self):
        folder=app.gateway_folder()
        if folder:
            try:
                os.startfile(str(folder))
            except OSError:
                self._toast.show_toast(t("embed.error"),"error")

    def _do_tray(self,on):
        win=getattr(self.owner,"window",None)
        if win and getattr(win,"tray",None):
            win.hub.config.set("tray_on_close",bool(on))

    def _do_autostart(self,on):
        if on:
            if not app.persistent_key() or not getattr(self.owner,"_primary",False):
                self._auto_row.switch.setChecked(False)
                self._toast.show_toast(t("parity.need_key"),"warning")
                return
            if not confirm(self,t("parity.launch"),t("parity.launch_ask")):
                self._auto_row.switch.setChecked(False)
                return
        app.CFG["start_with_hub"]=bool(on)
        app.save_config(app.CFG)
        self._toast.show_toast(t("embed.saved"),"success")

    def _do_sync_toggle(self,on):
        if on:
            if not self._do_sync(authorize=True):
                self._sync_row.switch.setChecked(False)
                return
        else:
            app.CFG.update(sync_workbuddy=False,sync_target="")
            app.save_config(app.CFG)
            self._toast.show_toast(t("toast.wb_off"),"info")
        self._tick()

    def _show_source(self):
        source=app.gateway_state()
        status=source["status"]
        self._source_wb.setVisible(bool(app.suggested_workbuddy_path()))
        self._source_info.setVisible(status!="isolated")
        self._source_action.setVisible(status!="isolated")
        self._key_help.setVisible(bool(getattr(self.owner,"_primary",False) and not app.CFG.get("api_key")))
        if status=="ready" and not source["using_key"]:
            status="available"
        self._source_info.setText(t("source.location")+"\n"+t("source."+status))
        if app.CFG.get("sealed_key") and not source["using_key"] and app.CFG.get("api_key"):
            self._source_info.setText(t("parity.saved_key"))
        self._source_open.setVisible(bool(app.gateway_folder()))
        self._source_explainer.setVisible(bool(app.gateway_folder()))
        self._auto_row.switch.setChecked(bool(app.CFG.get("start_with_hub")),animate=False)
        self._sync_row.switch.setChecked(app.auto_sync_enabled(),animate=False)
        self._source_action.setText(t("source.create" if status=="missing" else "source.reload"))
        self._source_action.setEnabled(not self._busy and not app.state_get()["server_ok"])
        self._set_key.setPlaceholderText(t("source.placeholder" if app.CFG.get("api_key") else "settings.key_ph"))

    def _source_pressed(self):
        if self._busy or app.state_get()["server_ok"] or app.state_get().get("connecting"):return
        source=app.gateway_state()
        if source["status"]=="isolated":return
        if source["status"]=="missing":
            app.create_gateway_folder()
        elif app.CFG.get("api_key") and not source["using_key"]:
            if not confirm(self,"Mistral Gateway",t("source.replace")):return
        if not self._discard_prompt_ok():return
        ok=app.read_gateway()
        if ok:
            self._p_dirty=False
            self._set_port.setText(str(app.CFG["port"]))
            self._models_dirty=True
            self._refresh_prompt_list()
        self._show_source()
        self._tick()
        if ok:self.owner.update_appearance()

    def _sync_settings_fields(self):
        self._set_key.clear()
        self._set_wb.setText(str(app.CFG.get("workbuddy_path") or ""))
        self._set_port.setText(str(app.CFG.get("port") or app.DEFAULT_PORT))
        win=getattr(self.owner,"window",None)
        if win and getattr(win,"tray",None):
            self._tray_row.switch.setChecked(bool(win.hub.config.get("tray_on_close",False)),animate=False)
        self._show_source()

    def _copy_endpoint(self):
        port = app.state_get().get("port") or app.CFG.get("port", 8788)
        url = "http://127.0.0.1:%s/v1" % port
        QApplication.clipboard().setText(url)
        self._toast.show_toast(t("copied", url=url), "success", 2000)

    def _open_web(self):

        if not app.state_get()["server_ok"]:
            self._toast.show_toast(t("embed.start_first"),"warning")
            return
        port = app.state_get().get("port") or app.CFG.get("port", 8788)
        webbrowser.open("http://127.0.0.1:%s/" % port)

    def _open_data_folder(self):
        try:
            app.DATA_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(app.DATA_DIR))
        except Exception as e:  # noqa: BLE001
            self._toast.show_toast(t("toast.open_folder_err", msg=str(e)), "error")

    def _finish_request(self):
        self._busy = False
        if self._shut:
            return False
        if getattr(self.owner, "_skin_pending", False):
            QTimer.singleShot(0, self.owner, self.owner.update_appearance)
        return True

    def _do_recheck(self):
        if self._busy or not app.CFG.get("api_key") or getattr(self.owner,"_refreshing",False):return
        self._busy=True
        self._recheck_btn.set_loading(True, "…")

        def done(res, err):
            if not self._finish_request():return
            self._recheck_btn.set_loading(False)
            self._tick()
            if err:
                self._toast.show_toast(t("embed.service"), "error")
            else:
                if res[0] and app.state_get().get("server_ok"):
                    app.sync_approved()
                self._toast.show_toast(res[1], "success" if res[0] else "error")

        run_async(self, app.refresh_status, done)


    def _do_sync(self,create=False,remove=False,authorize=False):
        custom=self._set_wb.text().strip()
        if custom and (not os.path.isabs(custom) or custom.startswith(("\\\\","//"))
                       or ".." in app.Path(custom).parts or "\x00" in custom):
            self._toast.show_toast(t("embed.wb_path"),"warning")
            return False
        previous=app.CFG.get("workbuddy_path","")
        if not remove and not app.local_token():
            self._toast.show_toast(t("embed.start_first"),"warning")
            return False
        app.CFG["workbuddy_path"]=custom
        accepted=False
        try:
            target=app.workbuddy_models_path()
            title=t("dialog.remove_wb_title") if remove else "WorkBuddy"
            message=t("dialog.remove_wb_text") if remove else t(
                "parity.sync_ask" if authorize else "embed.wb_confirm",path=target)
            if not confirm(self,title,message):
                return False
            legacy=0 if remove else app.legacy_count()
            if legacy and not confirm(self,"WorkBuddy",t("parity.adopt",n=legacy)):
                return False
            ok,msg=app.update_workbuddy(remove=remove,create=create,adopt=bool(legacy))
            if ok:
                if authorize:
                    app.CFG.update(sync_workbuddy=True,sync_target=str(target))
                elif remove or not app.auto_sync_enabled():
                    app.CFG.update(sync_workbuddy=False,sync_target="")
                app.save_config(app.CFG)
                accepted=True
                self._source_wb.setVisible(bool(app.suggested_workbuddy_path()))
                self._sync_row.switch.setChecked(app.auto_sync_enabled(),animate=False)
            app.state_set(wb_ok=ok,wb_status=msg)
            self._toast.show_toast(msg,"success" if ok else "warning",3800)
            return ok
        except (ValueError, TypeError, OSError):
            self._toast.show_toast(t("embed.wb_format"),"error")
            return False
        finally:
            if not accepted:
                app.CFG["workbuddy_path"]=previous
            self._tick()

    def _key_actions(self):
        online=bool(app.SERVER.get("obj"))
        entered=bool(self._set_key.text().strip())
        # Do not offer two Start buttons, or accidentally rotate the local
        # client token by rechecking a key that is already connected.
        self.gateway.setVisible(online or (bool(app.STATE.get("key_ok")) and not entered))
        self.local_key.setVisible(online)
        self._set_key_btn.setVisible(entered or not online and not app.STATE.get("key_ok"))
        self._set_key_btn.setEnabled(not (self._busy or app.STATE.get("connecting"))
                                     and bool(entered or app.CFG.get("api_key")))

    def _do_save_key(self, _clicked=False, *, use_loaded=False):
        if self._busy or app.state_get().get("connecting"):return
        # Only manually typed keys may be remembered; the original desktop key
        # never enters a text field, the web UI or the Hub profile.
        typed="" if use_loaded else self._set_key.text().strip()
        key=typed or app.CFG.get("api_key","")
        from_source=not typed and app.gateway_state()["using_key"]
        remember=bool(typed and self._remember_row.switch.isChecked())
        if not key:
            self._toast.show_toast(t("toast.key_empty"),"warning")
            return
        # A click on Connect for the discovered local Gateway is already
        # explicit. Reading the source itself never initiates a network call.
        if not from_source and not confirm(self,t("embed.connect"),t("embed.session")):return
        if not use_loaded:
            self._set_key.clear()
            self._remember_row.switch.setChecked(False,animate=False)
            if self._set_key.echoMode() != QLineEdit.Password:
                self._toggle_echo(self._set_key)
        self._set_key_btn.set_loading(True,t("working"))
        self._busy=True
        self._tick()
        def done(res,err):
            if not self._finish_request():return
            self._set_key_btn.set_loading(False)
            if err or not res or not res[0]:
                msg=res[1] if res else t("embed.service")
                if not app.SERVER.get("obj") and not typed:
                    app.set_verified_details(None,False,msg)
                self._toast.show_toast(msg,"error")
                self._tick()
                return
            app.stop_server()
            app.set_verified_key(key,from_source=from_source)
            app.set_verified_details(res[2])
            save_failed=False
            if typed:
                app.CFG.update(sealed_key="",start_with_hub=False)
                if remember:
                    save_failed=not app.remember_verified()
                try:
                    app.save_config(app.CFG)
                except (ValueError,OSError):
                    save_failed=True
            self._show_source()
            if not app.start_server_auto():
                self._toast.show_toast(app.SERVER["error"],"error")
            elif save_failed:
                self._toast.show_toast(t("parity.save_failed"),"warning",5500)
            else:
                self._toast.show_toast(t("embed.session_ok"),"success",2600)
            self._tick()
        run_async(self,lambda:app.check_key({"api_key":key}),done)

    def _toggle_gateway(self):
        if self._busy or app.state_get().get("connecting"):return
        if app.state_get()["server_ok"]:
            app.stop_server()
            self._toast.show_toast(t("embed.stop_ok"))
        elif self._set_key.text().strip() and self._page=="settings":
            self._do_save_key()
            return
        elif not app.CFG.get("api_key"):
            self._open_setup()
        elif not app.state_get().get("key_ok"):
            self._do_save_key(use_loaded=True)
            return
        elif not app.start_server_auto():
            self._toast.show_toast(app.SERVER.get("error") or t("embed.no_key"),"error")
        self._tick()

    def _token_copy(self):
        if app.local_token() and confirm(self,t("embed.key_local"),t("embed.key_copy")):
            QApplication.clipboard().setText(app.local_token())
            self._toast.show_toast(t("embed.copied"),"success")

    def _do_apply_port(self):
        try:
            port=int(self._set_port.text().strip())
            if not 1024<=port<=65535:raise ValueError
        except ValueError:
            self._toast.show_toast(t("toast.port_bad"),"error")
            return
        if app.state_get()["server_ok"] and not app.start_server(port):
            self._toast.show_toast(app.SERVER["error"],"error")
            return
        app.CFG["port"]=port
        app.save_config(app.CFG)
        app.state_set(port=port)
        self._tick()
        self._toast.show_toast(t("embed.saved"),"success")

    def _fill_original_wb(self):
        hint=app.suggested_workbuddy_path()
        if not hint:return
        self._set_wb.setText(hint)
        self._set_wb.setFocus()
        self._set_wb.selectAll()
        self._toast.show_toast(t("revisit.wb_pending"),"info",3800)

    def _browse_wb(self):
        path,_=QFileDialog.getOpenFileName(self,t("settings.wb_path"),str(app.workbuddy_models_path().parent),"models.json (models.json)")
        if path:self._set_wb.setText(path)

    def _reset_wb(self):
        self._set_wb.clear()
        app.CFG.update(workbuddy_path="",sync_workbuddy=False,sync_target="")
        self._source_wb.setVisible(bool(app.suggested_workbuddy_path()))
        self._sync_row.switch.setChecked(False)
        app.save_config(app.CFG)
        self._tick()

    def _do_theme(self,mode):
        self.owner.appearance("theme",mode)

    def _do_language(self,lang):
        self.owner.appearance("language",lang)

    def _do_remove_wb(self):
        self._do_sync(remove=True)

    def _do_reset_key(self):
        if self._busy or not confirm(self,t("dialog.reset_key_title"),t("parity.reset")):return
        self._set_key.clear()
        if self._set_key.echoMode() != QLineEdit.Password:
            self._toggle_echo(self._set_key)
        app.shutdown()
        app.CFG.update(start_with_hub=False,sealed_key="",sync_workbuddy=False,sync_target="")
        app.save_config(app.CFG)
        self._show_source()
        self._tick()


    def show_tour(self):
        if self._tour is not None or self._p_dirty:
            return
        self._before_tour = (self._models_filter.value(), self._model_search.text())
        self._models_filter.setValue("all", emit=False)
        with QSignalBlocker(self._model_search):
            self._model_search.clear()
        self._filter_models()
        self._tour = Tour(self._root, TOUR_STEPS, self._tour_route,
                          lambda k: self._tour_targets.get(k), self._tour_done)
        self._tour.setGeometry(self._root.rect())
        self._tour.show()
        self._tour.raise_()
        self._tour.setFocus()

    def _tour_route(self, key):
        if key == "models":
            self._models_filter.setValue("vibe" if self._tour and TOUR_STEPS[self._tour.i]["key"] == "glm" else "all", emit=True)
        self.show_page(key)

    def _tour_done(self, completed):
        group, search = self._before_tour
        self._models_filter.setValue(group, emit=False)
        with QSignalBlocker(self._model_search):
            self._model_search.setText(search)
        self._filter_models()
        self._tour = None
        app.CFG["onboarding_done"] = True
        app.save_config(app.CFG)
        self.show_page("home")
        if completed:
            self._toast.show_toast(t("tour.finish"), "success", 3200)

    # ---------------------------------------------------------------- tick

    def _tick(self):
        if self._shut:
            return
        st = app.state_get()
        port = st.get("port") or app.CFG.get("port", 8788)
        online = bool(st.get("server_ok"))
        self._dot.set_online(online)
        self.web_button.setVisible(online)
        connecting=bool(st.get("connecting") or self._busy)
        self._home_stop.setVisible(online)
        self._home_stop.setEnabled(online and not connecting)
        self._setup.setVisible(not online)
        self._setup.setText(t("parity.checking" if connecting else "parity.start" if st.get("key_ok")
                              else "parity.connect" if app.CFG.get("api_key") else "home.setup"))
        self._setup.setEnabled(not connecting)
        self._wb_sync.setEnabled(online and not connecting)
        self._copy_url_button.setEnabled(online)
        self._key_actions()
        self.gateway.setEnabled(not connecting)
        self._recheck_btn.setVisible(bool(app.CFG.get("api_key")))
        self.gateway.setText(t("embed.stop" if online else "embed.start"))
        self.local_key.setEnabled(online)
        self._source_action.setEnabled(not connecting and not online)
        self._recheck_btn.setEnabled(bool(app.CFG.get("api_key")) and not connecting and
                                     not getattr(self.owner,"_refreshing",False))
        self._status_txt.setText((":%s" % port) if online else t("parity.checking" if connecting else "home.offline"))
        url = "http://127.0.0.1:%s/v1" % port
        b = st.get("budgets") or {}
        sig = (online, port, connecting, bool(app.CFG.get("api_key")),app.SERVER.get("error"),app.CFG.get("workbuddy_path"), app.auto_sync_enabled(), app.gateway_state()["using_key"], st.get("key_ok"), st.get("key_msg"), st.get("plan"), repr(b), st.get("budget_status"), st.get("wb_ok"),
               st.get("wb_status"), tuple(sorted((st.get("limits") or {}).items())), st.get("glm54_vibe"),
               tuple(st.get("models") or ()))
        if sig != self._sig:
            self._sig = sig
            self._hero_title.setText(t("parity.active" if online else "parity.checking" if connecting
                                       else "parity.idle" if app.CFG.get("api_key") else "home.offline"))
            if online:
                subtitle = t("parity.account") if getattr(self.owner,"_primary",False) else t("home.listening", port=port)
            elif connecting:
                subtitle = t("home.key_checking")
            elif app.SERVER.get("error"):
                subtitle = app.SERVER["error"]
            elif app.gateway_state()["using_key"] and st.get("key_ok") is None:
                subtitle = t("parity.source_default")
            elif app.persistent_key() and st.get("key_ok") is None:
                subtitle = t("parity.saved_key")
            elif not app.CFG.get("api_key"):
                subtitle = t("home.setup_sub")
            else:
                subtitle = t("home.offline_sub")
            self._hero_sub.setText(subtitle)
            self._pill_key.setVisible(st.get("key_ok") is not None or bool(app.CFG.get("api_key")))
            self._pill_plan.setVisible(bool(st.get("plan")))
            self._pill_lim.setVisible(bool(st.get("limits")))
            self._hero_url.setText(url)
            kok = st.get("key_ok")
            if kok:
                self._set_pill(self._pill_key, t("home.key_ok"), P.green, P.green_soft)
            elif kok is False:
                self._set_pill(self._pill_key, t("home.key_bad"), P.red, P.red_soft)
            elif app.CFG.get("api_key"):
                self._set_pill(self._pill_key, t("source.found"), P.amber, P.amber_soft)
            else:
                self._set_pill(self._pill_key, t("embed.key_missing"), P.amber, P.amber_soft)
            self._set_pill(self._pill_plan, t("home.plan_tag", plan=st.get("plan") or "—"), P.accent, "rgba(255,138,31,0.18)")
            lim = st.get("limits") or {}
            self._pill_plan.setProperty("fullLabel",self._pill_plan.text())
            self._pill_lim.setProperty("fullLabel",t("home.limits_tag", req=lim.get("req") or "–", tok=lim.get("tokens") or "–") if lim else "")
            self._fit_metrics()
            self._w_vibe.update_budget(b.get("vibe"), waiting=not kok)
            self._w_api.update_budget(b.get("api"), waiting=not kok)
            wb_ok = st.get("wb_ok")
            self._wb_status.setText((st.get("wb_status") or t("parity.wb_ready" if app.auto_sync_enabled() else "home.wb_idle"))
                                    if online else t("parity.wb_paused" if app.auto_sync_enabled() else "parity.wb_offline"))
            col = P.green if wb_ok else (P.amber if wb_ok is False else P.muted)
            self._wb_status.setStyleSheet(f"QLabel {{ color: {col}; font-size: 13px; font-weight: 600; }}")
            routes=app.workbuddy_routes(st)
            self._route_summary.setText(t("new724.routes",api=len(routes["api"]),vibe=len(routes["vibe"])) if kok else t("new724.verify"))
            self._wb_path.setText(app.workbuddy_models_path().name)
            self._wb_path.setToolTip(str(app.workbuddy_models_path()))
            self._refresh_glm()
            if tuple(st.get("models") or ()) != self._model_snapshot:
                self._models_dirty = True
            if self._page == "models" and self._models_dirty:
                self._refresh_models()
        self._refresh_banners(st)
        recent=(st["usage_revision"],st["totals"]["requests"],tuple(row.get("t") for row in st["usage"][:6]))
        if recent!=self._recent_sig:
            self._recent_sig=recent
            self._refresh_recent(st)
        if self._page == "activity":
            self._refresh_activity()

    @staticmethod
    def _set_pill(w, text, fg, bg):
        w.setText(text)
        w.setStyleSheet(f"QLabel {{ color: {fg}; background: {bg}; border-radius: 9px; padding: 3px 10px; font-size: 11px; font-weight: 700; }}")

