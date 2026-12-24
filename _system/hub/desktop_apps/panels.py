"""Local CPU and GPU panels. No external app launch or third-party windows."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import math
import time
from PySide6.QtCore import QEvent, Property, QRectF, Qt, QObject, QTimer, QPointF, QPropertyAnimation, QEasingCurve, QSize, QPoint, QRect, QVariantAnimation, QSignalBlocker
from PySide6.QtGui import QBrush, QFont, QRadialGradient, QColor, QIcon, QPixmap, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QFrame, QGraphicsOpacityEffect,
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar,
    QSizePolicy, QVBoxLayout, QWidget)

from hub_shell import HubPageScroll
from .sensors import History, Reader, pawnio_registration
from .cpu_telemetry import sensor_helper_version, stop_lease
from .sensor_session import SensorSession
from .native_thermal_attempt import available as thermal_attempt_available, reserve as reserve_thermal_attempt
from .thermal_preferences import thermal_prefs, thermal_cpu_source, temperature
from .core_temp_provider import SOURCE as ALCPU_SOURCE
from .thermal_geometry import donor_size, safe_point, desktop_icon_grid, work_area, mini_size, snap_point
from .thermal_drag import DragSurface, DragController, EdgeCue, FrozenSurface, Seam, JoinAfterglow, RailJoin, screen_at


def label(value="", role="", wrap=False):
    out = QLabel()
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setText(str(value))
    out.setObjectName(role)
    out.setWordWrap(wrap)
    out.setMinimumWidth(0)
    if role in ("device","muted","data","tableHead","tableCell","section","title","fieldTitle","chip","subLabel","signal"):
        out.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
    return out


class MotionButton(QPushButton):
    """Static high-DPI glyph; show keyboard focus without a mouse-hover outline."""
    def __init__(self, text=""):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.keyboard_focus = False

    def glyph(self, owner, kind):
        self.owner, self.kind = owner, kind
        self.setIconSize(QSize(18,18))
        self.draw_glyph()

    def draw_glyph(self):
        image = QPixmap(48,48)
        image.setDevicePixelRatio(2)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = QColor(thermal_palette(self.owner.theme)[4])
        p.setPen(QPen(ink,1.85,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
        def line(x1,y1,x2,y2):
            p.drawLine(QPointF(x1,y1),QPointF(x2,y2))
        if self.kind in ("detach","dock"):
            path = QPainterPath(QPointF(10,4.8))
            path.lineTo(6.5,4.8)
            path.quadTo(3.5,4.8,3.5,7.8)
            path.lineTo(3.5,17.5)
            path.quadTo(3.5,20.5,6.5,20.5)
            path.lineTo(16.2,20.5)
            path.quadTo(19.2,20.5,19.2,17.5)
            path.lineTo(19.2,14)
            p.drawPath(path)
            dock = self.kind=="dock"
            line(10,14,19.5,4.5)
            pos,sign = (10,1) if dock else (19.5,-1)
            line(pos,24-pos,pos+sign*6,24-pos)
            line(pos,24-pos,pos,24-pos-sign*6)
        elif self.kind=="refresh":
            p.translate(12,12)
            for _ in range(2):
                p.drawArc(QRectF(-8,-8,16,16),26*16,130*16)
                line(7.2,-8,7.2,-3.2)
                line(7.2,-3.2,2.6,-3.2)
                p.rotate(180)
        elif self.kind=="widget":
            p.drawRoundedRect(QRectF(3.4,4.6,17.2,14.8),3,3)
            p.drawRoundedRect(QRectF(5.8,11.2,7.5,5.6),1.55,1.55)
        elif self.kind=="expand":
            p.drawRoundedRect(QRectF(3.5,4.3,17,15.6),3.2,3.2)
            line(7.5,15.8,16.5,8.3)
            line(11.8,8.3,16.5,8.3)
            line(16.5,8.3,16.5,12.9)
        elif self.kind=="settings":
            for y,x in ((7,8),(17,16)):
                line(3,y,x-3,y)
                line(x+3,y,21,y)
                p.drawEllipse(QPointF(x,y),2.8,2.8)
        else:
            up = self.kind=="up"
            y = 15 if up else 9
            line(6,y,12,24-y)
            line(12,24-y,18,y)
        p.end()
        self.setIcon(QIcon(image))

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if not event.isAutoRepeat():
                self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.keyboard_focus and self.hasFocus():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(self.palette().buttonText().color(),2))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5,1.5,-1.5,-1.5),8,8)


def button(text, callback, hint="", role=""):
    b = MotionButton(text)
    b.setObjectName(role)
    b.setCursor(Qt.CursorShape.ArrowCursor)
    b.setToolTip(hint or text)
    b.setAccessibleName(hint or text)
    b.clicked.connect(lambda _: callback())
    return b


def row(box, gap=8):
    out = QHBoxLayout()
    out.setSpacing(gap)
    box.addLayout(out)
    return out


class Grip(MotionButton):
    """Move these views only. No global input hooks."""
    def __init__(self, owner, key, visible=None):
        self.owner, self.key, self.start = owner, key, None
        self.is_return = owner.floating(key)
        self.dragging = False
        self.return_target = None
        self.origin = None
        self.caption = (owner.text("Повернути", "Dock") if self.is_return
                        else owner.text("Від’єднати", "Detach"))
        super().__init__(self.caption if visible is None else "")
        self.glyph(owner,"dock" if self.is_return else "detach")
        self.base_text = self.text()
        self.setAccessibleName(self.caption + " · " + key[:8])
        self.setToolTip(self.caption + " · " + (
            owner.text("Перетягніть на Hub або натисніть Enter", "Drag onto Hub or press Enter")
            if self.is_return else owner.text("Натисніть, перетягніть або натисніть Enter", "Click, drag or press Enter")))
        self.setObjectName("grip")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.clicked.connect(self.toggle)

    def toggle(self):
        if self.is_return:
            self.owner.dock(self.key)
        else:
            self.owner.detach(self.key)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.globalPosition().toPoint()
            self.origin = self.window().frameGeometry().topLeft()
            self.dragging = False
            self.return_target = None
        super().mousePressEvent(event)

    def destination(self, point):
        owner = self.owner
        targets = []
        if self.key in ("cpu", "gpu"):
            other = "gpu" if self.key == "cpu" else "cpu"
            if owner.floating(other):
                targets.append(("join", owner.frames[other]))
            if owner.floating("thermal"):
                targets.append(("thermal", owner.frames["thermal"]))
        targets.append(("hub", owner.window))
        for action, target in targets:
            if target.isVisible() and not target.isMinimized() and target.geometry().contains(point):
                return action
        return None

    def mouseMoveEvent(self, event):
        where = event.globalPosition().toPoint()
        if (self.start is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (self.dragging or (where - self.start).manhattanLength() >= QApplication.startDragDistance())):
            self.setDown(False)
            if not self.is_return:
                self.start = None
                self.releaseMouse()
                self.owner.detach(self.key, where)
            else:
                self.dragging = True
                self.setCursor(Qt.CursorShape.SizeAllCursor)
                self.window().move(self.origin + where - self.start)
                action = self.destination(where)
                if action != self.return_target:
                    self.return_target = action
                    self.setText(self.owner.text("Об’єднати", "Combine") if action == "join"
                                 else self.owner.text("Приєднати", "Dock") if action else self.base_text)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def finish(self):
        self.start = None
        self.dragging = False
        self.return_target = None
        self.setDown(False)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setText(self.base_text)

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            where = event.globalPosition().toPoint()
            action, owner, key = self.destination(where), self.owner, self.key
            self.finish()
            event.accept()
            if owner.closing:
                return
            if action == "join":
                owner.dock("cpu")
                owner.dock("gpu")
                if not owner.floating("thermal"):
                    owner.detach("thermal")
                owner.focus("thermal")
            elif action:
                owner.dock(key)
            else:
                window = self.window()
                screen = QApplication.screenAt(where) or window.screen()
                if getattr(window,"glance",False):
                    window.place_widget(window.pos(),screen,True)
                    return
                limits = screen.availableGeometry()
                # Never leave a title bar beyond the desktop.
                window.move(max(limits.left(), min(window.x(), limits.right()+1-window.width())),
                            max(limits.top(), min(window.y(), limits.bottom()-45)))
            return
        self.start = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.dragging and event.key() == Qt.Key.Key_Escape:
            self.window().move(self.origin)
            self.finish()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
            return
        super().keyPressEvent(event)


def thermal_palette(theme):
    if theme in ("dark","graphite"):
        bg,panel,tint,edge = (("#1b1c1f","#222429","#2c2f35","#363b44") if theme=="graphite" else
                              ("#0b0b0c","#141517","#1f2125","#292c32"))
        return (bg,panel,tint,edge,"#f5f7fa","#abb1b8","#92d6c2","#9fc2ec")
    bg = "#fbfaf7" if theme=="warm" else "#ffffff"
    return (bg,"#ffffff","#f3f5f8","#dfe4e6","#111926","#53616d","#24695c","#355e91")


def heat_skin(theme):
    bg,panel,tint,edge,ink,muted,cpu,gpu = thermal_palette(theme)
    dark = theme in ("dark","graphite")
    hover = "#2a2e35" if dark else "#e8edf4"
    return f"""
    QWidget#Surface, QScrollArea, QWidget#Canvas {{background:{bg}; border:none;}}
    QWidget {{color:{ink}; font:13px "Inter", "Segoe UI";}}
    QWidget#ThermalCard {{background:{panel}; border:1px solid {edge}; border-radius:16px;}}
    QLabel {{background:transparent; border:none;}}
    QLabel#device {{font-size:19px;font-weight:700;}}
    QLabel#cpuLive,QLabel#gpuLive {{font-size:25px; font-weight:700;letter-spacing:-0.5px;}}
    QLabel#cpuLive,QLabel#cpuValue {{color:{cpu};}}
    QLabel#gpuLive,QLabel#gpuValue {{color:{gpu};}}
    QLabel#cpuValue,QLabel#gpuValue {{font-size:13px;font-weight:650;}}
    QLabel#subLabel {{color:{muted};font-size:11px;}}
    QLabel#fieldName {{color:{muted};font-size:12px;}}
    QLabel#sensorName {{font-weight:550; font-size:12px;}}
    QLabel#signal {{font-size:12px;font-weight:650;}}
    QLabel#fieldTitle {{font-size:13px; font-weight:650;padding-top:3px;}}
    QFrame#CpuSourceCard {{background:{tint};border:1px solid {edge};border-radius:11px;}}
    QLabel#CpuSourceTitle {{font-size:12px;font-weight:650;}}
    QLabel#CpuSourceDetail {{color:{muted};font-size:12px;}}
    QPushButton#setupSource {{background:transparent;color:{cpu};border:none;padding:3px 0;text-align:left;}}
    QPushButton#setupSource:focus {{border:1px solid {cpu};}}
    QProgressBar#CpuProgress {{border:none;background:{edge};border-radius:2px;}}
    QProgressBar#CpuProgress::chunk {{background:{cpu};border-radius:2px;}}
    QPushButton#CpuSourceCheck {{border:1px solid {edge};background:{panel};padding:4px 8px;}}
    QPushButton#CpuSourceCheck:hover {{background:{hover};}}
    QFrame#metricHeader {{background:{tint};border-radius:12px;border:none;}}
    QFrame#dataLine {{background:{edge};max-height:1px;}}
    QLabel#chip {{background:{tint};font-size:11px;color:{muted};padding:4px 8px;border-radius:7px;}}
    QLabel#quiet {{color:{muted};font-size:12px;}}
    QLabel#reading {{font-size:13px;font-weight:600;}}
    QLabel#reading[missing="true"] {{color:{muted};font-weight:400;}}
    QLabel#tableHead {{color:{muted};font-size:11px;font-weight:650;padding-bottom:5px;border-bottom:1px solid {edge};}}
    QLabel#tableCell {{font-size:12px;}}
    QLabel[objectName^="metric_"] {{font-size:12px;font-weight:650;}}
    QLabel#title {{font-family:"Inter Display"; font-size:25px; font-weight:700;}}
    QLabel#section {{font-size:16px; font-weight:650;}}
    QLabel#number {{font-family:"Inter Display"; font-size:49px; font-weight:700; letter-spacing:-1px;}}
    QLabel#muted {{color:{muted}; font-size:12px;}}
    QLabel#stat {{font-size:17px; font-weight:650;}}
    QLabel#cpu, QLabel#gpu {{font-size:12px; font-weight:650; letter-spacing:0.5px;}}
    QLabel#cpu {{color:{cpu};}} QLabel#gpu {{color:{gpu};}}
    QFrame#Session {{background:{tint}; border:none; border-radius:12px;}}
    QLabel#data {{font-size:13px; font-weight:600;}}
    QPushButton, QComboBox {{background:{tint}; border:none; color:{ink};
        border-radius:9px; padding:7px 10px; font-weight:550; min-height:18px;}}
    QPushButton#grip {{padding:6px 8px;}}
    QPushButton#unit {{padding:5px; border-radius:8px;}}
    QPushButton:hover, QComboBox:hover {{background:{hover};}}
    QPushButton:pressed {{background:{edge};}}
    QPushButton#unit:checked {{background:{ink};color:{bg};}}
    QPushButton:disabled {{color:{muted};}}
    QMenu, QComboBox QAbstractItemView {{background:{panel}; color:{ink}; border:1px solid {edge};
        padding:6px; selection-background-color:{tint};}}
    QMenu::item {{padding:7px 18px; border-radius:7px;}}
    QMenu::item:selected {{background:{hover};}}
    QScrollBar:vertical {{background:transparent;width:0px;max-width:0px;margin:0;}}
    QScrollBar:horizontal {{background:transparent;height:0px;max-height:0px;margin:0;}}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height:0;}}
    """



def compact_skin(theme,widget):
    bg,panel,tint,edge,ink,muted,cpu,gpu=thermal_palette(theme)
    return heat_skin(theme)+f"""
    QWidget#Surface, QWidget#Canvas {{background:{bg}; border:none;}}
    QWidget#ThermalCard {{border-radius:10px;}}
    QWidget#MiniCanvas {{background:{panel};border:1px solid {edge};border-radius:14px;}}
    QWidget#Surface[widgetFace="true"] {{background:transparent;}}
    QWidget {{font:11px "Segoe UI";}}
    QLabel#section, QLabel#title {{font:600 12px "Segoe UI";}}
    QLabel#device {{font-size:12px;font-weight:650;}}
    QLabel#cpu, QLabel#gpu {{font-size:10px;letter-spacing:0.4px;}}
    QLabel#cpuLive, QLabel#gpuLive {{font-size:17px;letter-spacing:0px;}}
    QLabel#subLabel,QLabel#muted,QLabel#tableHead,QLabel#chip {{font-size:10px;}}
    QLabel#signal {{font-size:11px;}}
    QLabel#fieldName,QLabel#sensorName,QLabel#tableCell,QLabel#cpuValue,QLabel#gpuValue {{font-size:11px;}}
    QLabel#chip {{padding:2px 3px;border-radius:5px;}}
    QLabel#tableHead {{padding-bottom:2px;}}
    QLabel[objectName^="metric_"] {{font-size:11px;}}
    QFrame#metricHeader {{border-radius:8px;}}
    QPushButton, QPushButton#grip,QPushButton#glanceButton,QComboBox {{font:600 11px "Segoe UI";padding:2px 5px;min-height:18px;border-radius:7px;}}
    QLabel#miniName {{font-size:11px; font-weight:600; color:{ink};}}
    QLabel#miniCpu, QLabel#miniGpu {{font:600 13px "Segoe UI";}}
    QLabel#miniCpu {{color:{cpu};}} QLabel#miniGpu {{color:{gpu};}}
    QLabel#miniBadge {{font:600 11px "Segoe UI";color:{muted};}}
    """

class Monitor(QObject):
    """One demand-driven reader, warmed off the GUI thread after the Hub is visible."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner, self.reader = owner, Reader() if owner.live else lambda: {}
        self.executor = ThreadPoolExecutor(2, thread_name_prefix="HubThermals")
        self.pending = None
        self.pending_mode = None
        self.cpu_mode = thermal_cpu_source(owner)
        self.source_check = None
        self.source_state = None
        self.driver_status=None
        self.reviewed_source=False
        self.sensor_version=None
        self.session=SensorSession()
        self.consent_result=None
        self.intent_note=None
        self.consent_scan=None
        self.consent_scan_next=0.0
        self.consent_busy=None
        self.stop_result=None
        self.next_source_check = 0.0
        self.stats = {}
        self.selected = {"cpu":"cpu0", "gpu":"gpu0"}
        self.next = 0
        self.interval = .9
        self.polled = self.stopped = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.pump)
        self.timer.setInterval(100)
        owner.window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.WindowStateChange) and not self.owner.closing:
            QTimer.singleShot(0, self.wake)
        return False

    def visible(self):
        return [frame for frame in self.owner.frames.values() if frame.isVisible()
                and not frame.window().isMinimized()]

    def wake(self):
        if self.stopped or self.owner.closing:
            return
        if not self.timer.isActive():
            self.next = 0
            self.timer.start()
        self.pump()

    def check_cpu_source(self):
        # Only while a full CPU panel is open. No setup, connection or UAC.
        if self.stopped or not self.owner.live or self.source_check is not None:
            return
        if time.monotonic() < self.next_source_check:
            return
        # Re-check in the worker without briefly hiding a known good result.
        if self.source_state is None:
            self.source_state = "checking"
        self.next_source_check = time.monotonic() + 1.5
        def inspect_source():
            from .sensor_consent import driver_readiness
            state=driver_readiness()
            return state, sensor_helper_version()
        self.source_check = self.executor.submit(inspect_source)
        for frame in self.visible():
            frame.redraw()

    @property
    def consent_state(self):return self.session.status

    def can_request_sensor(self):
        # The existing foreground/UAC path is available only in the built-in
        # mode. Worker repeats the independent external-process exclusion.
        return self.session.can_request()

    def _note_sensor_progress(self,now):
        from .sensor_consent import _helper_running
        history=self.stats.get(self.selected["cpu"])
        sample=history.latest if history and history.valid and not history.stale(now,self.interval) else None
        frame=sample.values.get("_cpu_sensor_lease") if sample else None
        if self.consent_scan is not None and self.consent_scan.done():
            try:self.consent_busy=self.consent_scan.result()
            except Exception:self.consent_busy=None
            self.consent_scan=None
        if self.session.may_recheck and frame is None and self.consent_scan is None and now>=self.consent_scan_next:
            self.consent_scan_next=now+1
            self.consent_scan=self.executor.submit(_helper_running)
        return self.session.observe(frame,now,int(time.time()*1000),self.consent_busy)

    def stop_local_sensor(self):
        # Only a native CPU card owns this action. It cannot start a helper or send it arguments.
        state=self.session.begin_stop()
        history=self.stats.get(self.selected["cpu"])
        cpu=history.latest.name if history and history.latest else ""
        if state is None:return
        self.stop_result=self.executor.submit(stop_lease,cpu,state)
        self.wake()
        for frame in self.visible():frame.redraw()

    def _request_sensor_from_native(self,valid_until,generation=None,kind="main"):
        """Only a consumed foreground receipt from the native navigation control."""
        if not thermal_attempt_available() or time.monotonic()>=valid_until:return False
        import queue
        import threading
        from .sensor_consent import offer
        portal=self.owner
        gate=portal.nav if kind=="main" else portal.nav_children.get(kind)
        def destination_now():
            if kind=="main":return portal.active=="thermal" and portal.current()=="thermal"
            return portal._thermal_destination_ready(kind)
        # Snapshot the route on the UI thread. The worker relies on the local
        # scope receipt below, not Qt's page object from a foreign thread.
        if (self.stopped or not portal.live or portal.closing or not self.can_request_sensor() or
            not self.reviewed_source or self.source_state not in ("registered","absent") or portal.covered or
            not destination_now() or not gate or not gate.authoritative(generation)):
            return False
        reading=self.stats.get(self.selected["cpu"])
        if (not reading or not reading.valid or not reading.latest or not reading.latest.values.get("amd")
            or "ryzen" not in reading.latest.name.casefold() or reading.latest.temp is not None):
            return False
        hwnd=portal.window.effectiveWinId()
        cpu=reading.latest.name
        limit=min(valid_until,time.monotonic()+2.1)
        result=queue.SimpleQueue()
        route_epoch=portal._finish_generation
        def ask():
            # Must still be foreground locally when the hardened helper actually requests UAC.
            try:
                result.put(offer(hwnd,cpu,_valid=lambda: not self.stopped and not portal.closing and
                           (kind=="toggle" or (portal.thermal_settings_visible if kind=="settings" else portal.active=="thermal")) and
                           portal._finish_generation==route_epoch and not portal.covered and time.monotonic()<limit and gate.authoritative(generation,ui=False)))
            except Exception:
                result.put("failed")
        # The latch lives for this Hub process, not this pane, helper lease,
        # or sensor session. Only burn it after the existing checks pass.
        if not self.session.start(time.monotonic()):return False
        if not reserve_thermal_attempt():
            self.session.receipt("blocked",time.monotonic())
            return False
        self.intent_note=None
        self.consent_result=result
        self.consent_busy=None
        threading.Thread(target=ask,name="Local sensor consent",daemon=True).start()
        self.wake()
        for frame in self.visible():frame.redraw()
        return True

    def pump(self):
        if self.stopped or self.owner.closing:
            return
        if getattr(getattr(self.owner.window,"hub",None),"config",None) is not None:
            self.interval = thermal_prefs(self.owner)[1]
        mode = thermal_cpu_source(self.owner)
        switched = mode != self.cpu_mode
        if switched:
            self.cpu_mode = mode
            for key in tuple(self.stats):
                if key.startswith("cpu"):
                    self.stats.pop(key, None)  # do not mix package vs hottest-core history
            self.next = 0
        frames = self.visible()
        shown = self.owner.window.isVisible() and not self.owner.window.isMinimized()
        enabled = bool(frames) or (self.owner.live and shown)
        now = time.monotonic()
        changed = switched
        if self.consent_result is not None:
            from queue import Empty
            try:
                self.session.receipt(self.consent_result.get_nowait(),now)
                self.consent_result=None
                self.intent_note=None
                changed=True
            except Empty:
                pass
        if self.source_check is not None and self.source_check.done():
            try:
                self.driver_status,self.sensor_version = self.source_check.result()
                self.source_state="registered" if self.driver_status=="running" else self.driver_status
                self.reviewed_source=self.sensor_version=="current"
                if self.driver_status in ("absent","stopped","disabled","unverified","unavailable"):
                    self.next_source_check=max(self.next_source_check,now+6.0)
            except Exception:
                self.driver_status,self.source_state,self.sensor_version,self.reviewed_source = "unavailable","unavailable",None,False
            self.source_check = None
            changed = True
        if (self.driver_status in ("absent","stopped","transition") and self.owner.active=="thermal" and
                self.source_check is None and now>=self.next_source_check and any(not f.floating for f in frames)):
            self.check_cpu_source()
        if self.stop_result is not None and self.stop_result.done():
            try:self.session.stop_result(self.stop_result.result())
            except Exception:self.session.stop_result(False)
            self.stop_result=None
            changed=True
        if self.pending is not None and self.pending.done():
            try:
                data = self.pending.result()
            except Exception:
                data = {}
            if self.pending_mode != mode:
                data = {key: row for key, row in data.items() if not key.startswith("cpu")}
            self.pending = self.pending_mode = None
            self.polled = True
            for key, history in self.stats.items():
                if key not in data or not enabled:
                    history.gap(now)
                    history.valid = False
            if enabled or self.session.remote or self.session.child or self.session.may_recheck:
                for key, sample in data.items():
                    self.stats.setdefault(key, History()).add(sample, now)
                for group, selected in self.selected.items():
                    if selected not in data:
                        self.selected[group] = next((key for key in data if key.startswith(group)), selected)
            changed = True
        if not enabled and not any((self.session.remote,self.session.child,self.session.may_recheck,self.consent_result)):
            if self.pending is None:self.timer.stop()
            return
        if self.pending is None and self.next <= now:
            self.next = now + (self.interval if frames or not self.polled else max(2.5,self.interval))
            self.pending_mode = mode
            sensor_idle = not any((self.session.remote, self.session.child, self.session.may_recheck,
                                   self.consent_result, self.stop_result)) and self.session.status!="starting"
            self.pending = (self.executor.submit(self.reader, mode, sensor_idle)
                            if self.owner.live else self.executor.submit(self.reader))
        # Do not keep displaying old numeric values as "live" if a device stalls.
        if self.pending is not None:
            for history in self.stats.values():
                if history.valid and history.stale(now,self.interval):
                    history.valid=False
                    history.gap(now)
                    changed=True
        if self._note_sensor_progress(now):
            changed=True
        if changed:
            for frame in frames:
                frame.redraw()

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self.timer.stop()
        self.session.close()
        if self.pending is not None:
            self.pending.cancel()
        if self.source_check is not None:self.source_check.cancel()
        if self.consent_scan is not None:self.consent_scan.cancel()
        self.owner.window.removeEventFilter(self)
        if hasattr(self.reader, "close"):
            self.executor.submit(self.reader.close)
        self.executor.shutdown(wait=False, cancel_futures=False)

def fmt(value, suffix="", precision=0):
    if value is None:
        return "—"
    if isinstance(value, (int,float)) and not isinstance(value, bool):
        return f"{value:.{precision}f}" + (" " + suffix if suffix else "")
    return str(value)[:110]


def bus_label(values):
    gen,width=values.get("bus_gen"),values.get("bus_width")
    return f"PCIe {gen:.0f}.0 ×{width:.0f}" if gen and width else None


class Trace(QWidget):
    """Draw only measured points in a fixed box, breaking the line on any sample gap."""
    def __init__(self, tone):
        super().__init__()
        self.tone=QColor(tone)
        self.points=()
        self.setMinimumSize(0,32)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setFixedHeight(40)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
    def refresh(self,history,temp):
        pts=tuple(row[1 if temp else 2] for row in history.series)[-38:] if history and history.valid else ()
        if self.points!=pts:
            self.points=pts
            self.update()
    def paintEvent(self,event):
        if not self.points or self.width()<28:
            return
        edge=self.width()-5
        pen=QPainter(self)
        pen.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        path=QPainterPath()
        last=None
        for idx,val in enumerate(self.points):
            if val is None:
                last=None
                continue
            x=4+(edge-4)*idx/max(1,len(self.points)-1)
            y=self.height()-5-(self.height()-10)*min(1,max(0,val/100))
            point=QPointF(x,y)
            if last is None:
                path.moveTo(point)
            else:
                mid=(last.x()+x)/2
                path.cubicTo(mid,last.y(),mid,y,x,y)
            last=point
        pen.setPen(QPen(self.tone,1.9,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        pen.drawPath(path)
        if last is not None:
            pen.setPen(Qt.PenStyle.NoPen)
            pen.setBrush(self.tone)
            pen.drawEllipse(last,3.2,3.2)
        pen.end()



class SensorLoader(QWidget):
    """Animated one-time progress for driver install and sensor start (theme-aware)."""
    STEPS_UK=("Підготовка","Драйвер PawnIO","Сенсори")
    STEPS_EN=("Preparing","PawnIO driver","Sensors")

    def __init__(self,parent,owner,text):
        super().__init__(parent)
        self.owner=owner
        self.tr=text
        self.phase="preparing"
        self._t=0.0
        self._timer=QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setMinimumHeight(78)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)

    def start(self,phase):
        if phase!=self.phase:
            self.phase=phase
            self._t=0.0
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def stop(self):
        if self._timer.isActive():
            self._timer.stop()

    def _tick(self):
        if self.owner.reduced:
            return
        self._t=(self._t+0.033)%1.0
        self.update()

    def step(self):
        return {"preparing":0,"installing":1,"warming":2,"reading":3}.get(self.phase,0)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        w,h=self.width(),self.height()
        bg,panel,tint,edge,ink,muted,cpu,gpu=thermal_palette(self.owner.theme)
        accent=QColor(cpu)
        phase_t=0.0 if self.owner.reduced else self._t
        # Animated ring on the left
        size=28.0
        cx,cy=18.0,min(h/2.0,26.0)
        rect=QRectF(cx-size/2,cy-size/2,size,size)
        track=QPen(QColor(edge),3.2)
        track.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track)
        p.drawEllipse(rect)
        arc=QPen(accent,3.2)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arc)
        p.drawArc(rect,int((-90+360*phase_t)*16),int(118*16))
        pulse=0.45+0.55*(0.5+0.5*math.sin(phase_t*2*math.pi*2))
        dot=QColor(accent);dot.setAlphaF(pulse)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(dot)
        p.drawEllipse(QPointF(cx,cy),2.5,2.5)
        # Three-step progress rail on the right
        left=50.0;right=w-10.0
        if right-left>150:
            steps=self.STEPS_EN if getattr(self.owner,"lang","uk")=="en" else self.STEPS_UK
            active=self.step()
            seg=(right-left)/(len(steps)-1)
            y=17.0
            p.setPen(QPen(QColor(edge),2.0))
            p.drawLine(QPointF(left,y),QPointF(right,y))
            if active>0:
                p.setPen(QPen(accent,2.0))
                p.drawLine(QPointF(left,y),QPointF(left+seg*min(active,len(steps)-1),y))
            f=QFont(self.font());f.setPixelSize(10)
            for i,name in enumerate(steps):
                x=left+seg*i
                if i<active:
                    p.setPen(Qt.PenStyle.NoPen);p.setBrush(accent);p.drawEllipse(QPointF(x,y),4.0,4.0)
                    col=QColor(muted);f.setBold(False)
                elif i==active:
                    grow=1.8+1.6*(0.5+0.5*math.sin(phase_t*2*math.pi*2))
                    halo=QColor(accent);halo.setAlpha(58)
                    p.setPen(Qt.PenStyle.NoPen);p.setBrush(halo);p.drawEllipse(QPointF(x,y),4.0+grow,4.0+grow)
                    p.setBrush(accent);p.drawEllipse(QPointF(x,y),4.2,4.2)
                    col=QColor(ink);f.setBold(True)
                else:
                    p.setPen(QPen(QColor(edge),2.0));p.setBrush(QColor(panel));p.drawEllipse(QPointF(x,y),3.6,3.6)
                    col=QColor(muted);f.setBold(False)
                p.setFont(f);p.setPen(col)
                fm=p.fontMetrics()
                tx=min(max(x-fm.horizontalAdvance(name)/2,left-6),max(left-6,w-10-fm.horizontalAdvance(name)))
                p.drawText(QPointF(tx,y+21),name)
            f.setBold(False)
        p.end()


class CpuSourceCard(QFrame):
    """A local request and clear fallback. No QtWebChannel method reaches it."""
    def __init__(self,parent):
        super().__init__()
        self.setObjectName("CpuSourceCard")
        self.parent_card=parent
        self.tr=parent.tr
        self.setAccessibleName(self.tr("Джерело температури ЦП","CPU temperature source"))
        body=QVBoxLayout(self)
        body.setContentsMargins(10,8,10,9);body.setSpacing(5)
        title=row(body)
        self.title=label("","CpuSourceTitle",True)
        self.detail=label("","CpuSourceDetail",True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title.addWidget(self.title,1)
        self.progress=QProgressBar()
        self.progress.setObjectName("CpuProgress")
        self.progress.setAccessibleName(self.tr("Підключення датчиків","Connecting sensors"))
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(54,4)
        self.progress.hide()
        title.addWidget(self.progress,0,Qt.AlignmentFlag.AlignVCenter)
        self.stop_action=button(self.tr("Зупинити","Stop"),self.parent_card.monitor.stop_local_sensor,
                                self.tr("Завершити лише сеанс датчиків ЦП","End only the CPU sensor session"),"stopSensor")
        title.addWidget(self.stop_action)
        self.loader=SensorLoader(self,parent.owner,self.tr)
        self.loader.hide()
        body.addWidget(self.loader)
        body.addWidget(self.detail)
        self.setup_link=button(self.tr("Офіційний випуск PawnIO ↗","Official PawnIO release ↗"),
                               self.open_official_release,
                               self.tr("Відкрити сторінку випуску в браузері","Open the release page in your browser"),"setupSource")
        self.setup_link.hide()
        body.addWidget(self.setup_link,0,Qt.AlignmentFlag.AlignLeft)
        self.hide()

    def open_official_release(self):
        # User-initiated navigation to the pinned vendor release, never a download or execution.
        if self.parent_card.monitor.source_state!="absent":
            return
        PAWNIO_OFFICIAL_RELEASE="https://github.com/namazso/PawnIO.Setup/releases/tag/2.2.0"
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(PAWNIO_OFFICIAL_RELEASE))

    def set_state(self,state):
        monitor=self.parent_card.monitor
        ready=state in ("registered","absent") and monitor.reviewed_source
        self.setup_link.setVisible(state=="absent" and not monitor.reviewed_source)
        title,info={
            "checking":self.tr_pair("Перевіряємо датчики","Checking sensors","Читаємо відомості Windows. Із GPU нічого не змінюється.","Reading Windows metadata. GPU readings are unaffected."),
            "registered":self.tr_pair("Датчики процесора","CPU sensors","Перевірений модуль не знайдено. Навантаження і частоти доступні окремо.","The verified helper was not found. Load and clocks are still available."),
            "disabled":self.tr_pair("PawnIO вимкнено","PawnIO is disabled","Hub не вмикає вимкнені системні драйвери. Інші показники доступні.","Hub leaves disabled system drivers unchanged. Other readings remain available."),
            "absent":self.tr_pair("Драйвер PawnIO не знайдено","PawnIO was not found","Натисніть «Температури» у бічній панелі — Hub встановить драйвер автоматично.","Select Temperatures in the sidebar — Hub will install the driver automatically."),
            "stopped":self.tr_pair("Драйвер PawnIO зупинено","PawnIO is stopped","Драйвер встановлено, але він не працює. Інші показники залишаються доступними.","The installed driver is not running. Other readings remain available."),
            "transition":self.tr_pair("Підготовка драйвера","Driver transition","Windows змінює стан PawnIO. Дані оновляться автоматично.","Windows is changing PawnIO’s state. Readings refresh automatically."),
            "unverified":self.tr_pair("Драйвер не пройшов перевірку","Driver not verified","Hub не підключається до цього драйвера. Залиште захист Windows увімкненим.","Hub will not connect to this driver. Keep Windows protections on."),
            "unavailable":self.tr_pair("Стан драйвера недоступний","Driver state unavailable","Windows не надала відомостей. Інші показники залишаються доступними.","Windows did not report a state. Other readings remain available."),
            "unknown":self.tr_pair("Датчики недоступні","Sensors unavailable","Windows не підтвердила стан драйвера.","Windows did not confirm the driver state."),
        }.get(state,self.tr_pair("Датчики недоступні","Sensors unavailable","Джерело не підтверджено.","The source wasn't verified."))
        if state in ("registered","absent") and not monitor.reviewed_source:
            title,info=self.tr_pair("Потрібен перевірений модуль датчиків","Verified sensor module required",
                          "Встановіть перевірений модуль Hub через довірений інсталятор. Копію з папки проєкту Hub не запускає з правами адміністратора. Інші показники доступні.",
                          "Install the verified module with a trusted installer. Hub does not elevate the project-folder copy. Other readings remain available.")
        if ready:
            if state=="absent":
                title,info=self.tr_pair("Драйвер встановиться автоматично","The driver installs automatically",
                        "Натисніть «Температури» у бічній панелі — Hub тихо встановить підписаний драйвер PawnIO і покаже температури ядер.",
                        "Select Temperatures in the sidebar — Hub will silently install the signed PawnIO driver and show per-core temperatures.")
            else:
                title,info=self.tr_pair("Дані датчиків","Sensor readings",
                        "Натисніть «Температури», щоб відкрити стандартний запит Windows.",
                        "Select Temperatures to open the standard Windows request.")
            if monitor.intent_note=="unverified":
                title,info=self.tr_pair("Локальне натискання не підтверджено","Local input not verified",
                        "Натисніть «Температури» безпосередньо у вікні Windows. Запит не відкривався.",
                        "Use the Temperatures button in the Windows window. No prompt was opened.")
            elif monitor.intent_note=="expired":
                title,info=self.tr_pair("Джерело ще не готове","Sensor source not ready",
                        "Натисніть «Температури» ще раз, коли Hub завершить перевірку датчиків.",
                        "Select Temperatures again after Hub has finished checking the sensors.")
        status=monitor.consent_state
        awaiting=monitor.intent_note=="connecting" and monitor.consent_state is None and monitor.can_request_sensor()
        state_frame=monitor.session.remote
        phase=getattr(monitor.session,"phase",None)
        show_stop=state_frame is not None and status not in ("starting","cancelled","stopping")
        self.stop_action.setVisible(show_stop)
        loader_phase=None
        stage_text={
            "preparing":self.tr_pair("Готуємо модуль датчиків","Preparing the sensor module",
                    "Перевіряємо драйвер і сенсори процесора…","Checking the driver and CPU sensors…"),
            "installing":self.tr_pair("Встановлюємо драйвер PawnIO","Installing the PawnIO driver",
                    "Одноразово. Драйвер підписаний і сумісний із HVCI. Це може зайняти кілька секунд…",
                    "One-time setup. The driver is signed and HVCI-compatible. This may take a few seconds…"),
            "warming":self.tr_pair("Запускаємо сенсори","Starting the sensors",
                    "Читаємо температури ядер і показники процесора…","Reading per-core temperatures and CPU telemetry…"),
        }
        if awaiting or status=="starting":
            loader_phase="preparing"
            title,info=self.tr_pair("Підключаємо драйвер датчиків","Connecting the sensor driver",
                    "Підтвердьте стандартний запит Windows для HubCpuSensors.exe — далі все відбудеться автоматично.",
                    "Confirm the standard Windows request for HubCpuSensors.exe — everything else is automatic.")
        elif status=="opened" and phase in ("preparing","installing","warming"):
            loader_phase=phase
            title,info=stage_text[phase]
        elif status and state in ("registered","absent",None):
            title,info={
                "starting":self.tr_pair("Очікуємо підтвердження Windows","Waiting for Windows consent",
                             "Перевірте, що Windows запитує дозвіл саме для HubCpuSensors.exe.",
                             "Check that Windows is requesting consent for HubCpuSensors.exe."),
                "opened":self.tr_pair("Готуємо модуль датчиків","Preparing the sensor module",
                             "Дані ЦП з’являться тут. Окремого вікна немає.",
                             "CPU readings will appear here. There is no separate window."),
                "active":self.tr_pair("CPU · наживо","CPU · live","",""),
                "unavailable":self.tr_pair("Драйвер ще не відповідає","Driver is not responding yet",
                             "Модуль ще працює. Непідтверджені температури не відображаються.","The module is still running. Unconfirmed temperatures are not displayed."),
                "no_readings":self.tr_pair("Модуль закрився без даних","Module exited without readings",
                             "Щоб спробувати знову, натисніть «Температури».","Select Temperatures to try again."),
                "ended":self.tr_pair("Сеанс датчиків завершено","Sensor session ended",
                             "Натисніть «Температури», щоб підключитися знову.","Select Temperatures to reconnect."),
                "cancelled":self.tr_pair("Підключення скасовано","Connection cancelled","Запит більше не з’явиться в цьому сеансі Hub.","No repeat request in this Hub session."),
                "busy":self.tr_pair("Один сеанс уже працює","One sensor session is running","Другий модуль не запускається.","Hub won't launch a second module."),
                "detached":self.tr_pair("Зв’язок із датчиками перервано","Sensor feed interrupted",
                             "Hub зачекає на завершення поточного модуля. Повторного запиту не буде.","Hub is waiting for the current module to exit. It will not ask again automatically."),
                "stopping":self.tr_pair("Завершення сеансу датчиків","Stopping sensor session","Чекаємо виходу модуля.","Waiting for the module to exit."),
                "inactive":self.tr_pair("Запит Windows не відкрився","Windows prompt didn't open",
                             "Поверніться у вікно Hub і натисніть «Температури» ще раз.",
                             "Return to the Hub window and select Temperatures again."),
                "review":self.tr_pair("Модуль не пройшов перевірку","Sensor module not verified",
                             "Температура ЦП недоступна. Запуск не виконувався.",
                             "CPU temperature is unavailable. The module was not started."),
                "failed":self.tr_pair("Не вдалося відкрити запит Windows","Couldn't open the Windows prompt",
                             "Навантаження й частота ЦП доступні окремо від температури.",
                             "CPU load and clock are still available separately."),
                "driver":self.tr_pair("Драйвер не підтверджено","Driver not verified","Hub не запустить модуль без перевіреного драйвера.","Hub won't launch the module without the reviewed driver."),
            }.get(status,self.tr_pair("Запуск зупинено","Launch blocked",
                                      "Залиште захист Windows увімкненим.","Keep Windows protections on."))
        if loader_phase:
            self.loader.start(loader_phase)
            self.loader.setVisible(True)
        else:
            self.loader.stop()
            self.loader.setVisible(False)
        if state_frame is not None and show_stop:
            left=state_frame.left(int(time.time()*1000))
            count=f"{left//60:02d}:{left%60:02d}"
            title+="  ·  "+count
        # Only an actual system-reported transition gets the slim bar; the install
        # and warm-up stages use the animated step loader instead.
        show_progress=state=="transition" and not loader_phase
        self.progress.setAccessibleName(self.tr("Драйвер змінює стан","Driver state is changing"))
        self.progress.setVisible(show_progress)
        if self.parent_card.owner.reduced:
            self.progress.setRange(0,1);self.progress.setValue(1)
        else:self.progress.setRange(0,0)
        self.title.setText(title);self.detail.setText(info);self.detail.setVisible(bool(info))

    def tr_pair(self,uk,en,a,b):
        return self.tr(uk,en),self.tr(a,b)


class Metrics(QWidget):
    def __init__(self, owner, key, compact=False):
        super().__init__()
        self.compact=compact
        self.owner, self.key, self.monitor = owner, key, owner.monitor
        self.setObjectName("ThermalCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        self.setMinimumWidth(0)
        self.rows, self.fields, self.signature = [], [], None
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(*((7,5,7,5) if compact else (16,14,16,14)))
        self.box.setSpacing(2 if compact else 9)
        top = row(self.box,4 if compact else 8)
        top.addWidget(label(key.upper(),key))
        self.summary=label("—","muted")
        top.addWidget(self.summary,1)
        self.selector=QComboBox()
        self.selector.setAccessibleName(self.tr("Вибір пристрою","Select device"))
        self.selector.setMinimumContentsLength(7)
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setFixedHeight(30)
        self.selector.currentIndexChanged.connect(self.choose)
        top.addWidget(self.selector)
        self.grip=None  # Detachment belongs to the shared seam, not the data headers.
        self.title=label("—","device",True)
        self.box.addWidget(self.title)
        strip=QFrame()
        strip.setObjectName("metricHeader")
        ruler=QHBoxLayout(strip)
        ruler.setContentsMargins(*((7,3,7,3) if compact else (12,9,12,9)))
        ruler.setSpacing(4 if compact else 8)
        self.live_mark=label("—",key+"Live")
        self.live_caption=label("","subLabel")
        self.sub_mark=label("—","signal")
        self.sub_caption=label("","subLabel")
        for item in (self.sub_caption,self.sub_mark,self.live_caption):
            item.setWordWrap(True)
        for item in (self.sub_caption,self.sub_mark):
            item.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        self.trace=Trace(thermal_palette(owner.theme)[6 if key=="cpu" else 7])
        if compact:
            self.trace.setMinimumHeight(0)
            self.trace.setFixedHeight(28)
        def pair(mark, caption):
            col=QVBoxLayout()
            col.setSpacing(1)
            for txt in (mark,caption):
                col.addWidget(txt)
            return col
        ruler.addLayout(pair(self.live_mark,self.live_caption),5)
        ruler.addWidget(self.trace,6)
        ruler.addLayout(pair(self.sub_mark,self.sub_caption),4)
        self.box.addWidget(strip)
        self.source_card=CpuSourceCard(self) if key=="cpu" and owner.live and not compact else None
        if self.source_card:
            self.box.addWidget(self.source_card)
        self.info_title=label(self.tr("Інформація про процесор","Processor information") if key=="cpu"
                              else self.tr("Інформація про відеокарту","Graphics information"),"fieldTitle")
        self.box.addWidget(self.info_title)
        self.info = QGridLayout()
        self.info.setHorizontalSpacing(3 if compact else 8)
        self.info.setVerticalSpacing(1 if compact else 6)
        for i,stretch in enumerate([25,24,26,25]):
            self.info.setColumnStretch(i,stretch)
        self.box.addLayout(self.info)
        cpu = [
            ("platform","Платформа","Platform","",0),
            ("clock","Частота","Frequency","MHz",0),
            ("vid","Напр. VID","VID","V",3),
            ("core_voltage","Напруга ядра","Core voltage","V",3),
            ("effective","Ефект. частота","Eff. frequency","MHz",0),
            ("stepping","Ревізія","Revision","",0),
            ("litho","Техпроцес","Lithography","",0),
            ("cpuid","CPUID","CPUID","",0),
            ("factory_tdp","TDP","Rated TDP","W",0),
        ]
        gpu = [
            ("link","Платформа","Platform","",0),
            ("clock","Частота ядра","Core frequency","MHz",0),
            ("vid","Напр. VID","VID","V",3),
            ("mem_clock","Част. пам’яті","Mem. clock","MHz",0),
            ("bios","VBIOS","VBIOS","",0),
            ("litho","Техпроцес","Lithography","",0),
            ("device_id","Device ID","Device ID","",0),
            ("spec_power","Ліміт плати","Board limit","W",0),
        ]
        self.field_signature=()
        for field,uk,en,unit,places in cpu if key=="cpu" else gpu:
            caption=label(self.tr(uk,en),"fieldName",True)
            caption.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            cell=label("","data",True)
            cell.setObjectName("metric_"+field)
            cell.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
            self.fields.append((caption,cell,field,unit,places))
            caption.setParent(self); cell.setParent(self)
            caption.hide(); cell.hide()
        self.separator=QFrame()
        self.separator.setObjectName("dataLine")
        self.separator.setFixedHeight(1)
        self.box.addWidget(self.separator)
        self.data_title=label("","fieldTitle")
        self.box.addWidget(self.data_title)
        totals=row(self.box)
        self.power=label("","chip")
        self.limit=label("","chip")
        for item in (self.power,self.limit):
            item.setWordWrap(True)
            item.setAlignment(Qt.AlignmentFlag.AlignCenter)
        totals.addWidget(self.power,6)
        totals.addWidget(self.limit,5)
        self.table=QGridLayout()
        self.table.setHorizontalSpacing(2 if compact else 3)
        self.table.setVerticalSpacing(2 if compact else 7)
        self.headers=[]
        for i,(uk,en) in enumerate((("Датчик","Sensor"),("Зараз","Now"),("Мін.","Min"),("Макс.","Max"),
                                    ("Сер.","Avg"),("Зав.","Load"))):
            self.table.setColumnStretch(i,15 if i else (37 if compact else 29))
            cell=label(self.tr(uk,en),"tableHead")
            cell.setAlignment(Qt.AlignmentFlag.AlignLeft if i==0 else
                              Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight)
            self.table.addWidget(cell,0,i)
            self.headers.append(cell)
        self.box.addLayout(self.table)
        self.note=label("","muted",True)
        self.box.addWidget(self.note)
        self.box.addStretch()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.trace.setVisible(thermal_prefs(self.owner)[2] and event.size().width()>=(290 if self.compact else 390))

    def tr(self,uk,en):
        return self.owner.text(uk,en)

    def choose(self,idx):
        key = self.selector.itemData(idx)
        if isinstance(key,str):
            self.monitor.selected[self.key]=key
            self.render()

    def place_fields(self, signature):
        if signature==self.field_signature:
            return
        self.field_signature=signature
        pos=0
        for caption,cell,field,unit,places in self.fields:
            self.info.removeWidget(caption); self.info.removeWidget(cell)
            visible=field in signature
            if visible:
                line=pos if pos<2 else (pos-2)//2+2
                col=0 if pos<2 else 2*(pos%2)
                caption.setContentsMargins((4 if self.compact else 8) if col else 0,0,0,0)
                self.info.addWidget(caption,line,col)
                self.info.addWidget(cell,line,col+1,1,3 if pos<2 else 1)
                pos+=1
            caption.setVisible(visible); cell.setVisible(visible)

    def add_rows(self, keys):
        if keys==self.signature:
            return
        for cells in self.rows:
            for cell in cells:
                self.table.removeWidget(cell)
                cell.deleteLater()
        self.rows, self.signature = [], keys
        for idx,(key,name,unit,_) in enumerate(keys,1):
            cells=[]
            for col in range(6):
                role="sensorName" if not col else (self.key+"Value" if col==1 else "tableCell")
                cell=label(name if not col else "—",role,not col)
                cell.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
                cell.setProperty("sensorKey",str(key))
                if col:
                    cell.setAlignment(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight)
                self.table.addWidget(cell,idx,col)
                cells.append(cell)
            self.rows.append(cells)

    @staticmethod
    def statistics(history,key):
        if history is None:
            return (None,None,None)
        if key=="temp":
            return history.low,history.high,history.total/history.count if history.count else None
        low,high,total,n = history.metrics.get(key,(None,None,0,0))
        return low,high,total/n if n else None

    def render(self):
        display_unit,_,graphs=thermal_prefs(self.owner)
        self.trace.setVisible(graphs and self.width()>=(290 if self.compact else 390))
        options=[k for k in self.monitor.stats if k.startswith(self.key)]
        selected=self.monitor.selected[self.key]
        if not options:
            options=[selected]
        current=self.monitor.stats.get(selected)
        model=current.latest if current else None
        enough=current and not current.stale(time.monotonic(),self.monitor.interval)
        sample=model if enough else None
        static=model.values if model else {}
        values = dict(sample.values) if sample else {}
        keys=("platform","stepping","litho","cpuid","factory_tdp","bios","device_id","spec_power")
        for name in keys:
            if name in static:
                values[name]=static[name]
        values["link"]=bus_label(static)
        value_name = self.tr("Процесор","Processor") if self.key=="cpu" else self.tr("Відеокарта","Graphics")
        self.title.setText(model.name if model else value_name)
        self.title.setToolTip(model.name if model else "")
        if tuple(self.selector.itemData(i) for i in range(self.selector.count())) != tuple(options):
            self.selector.blockSignals(True)
            self.selector.clear()
            for i,key in enumerate(options):
                self.selector.addItem(f"{self.key.upper()} #{i}",key)
            self.selector.setCurrentIndex(max(0,self.selector.findData(selected)))
            self.selector.blockSignals(False)
        elif self.selector.currentData()!=selected:
            self.selector.blockSignals(True)
            self.selector.setCurrentIndex(max(0,self.selector.findData(selected)))
            self.selector.blockSignals(False)
        self.selector.setVisible(len(options)>1)
        self.selector.setEnabled(len(options)>1)
        self.selector.setToolTip(model.name if model else value_name)
        gpu = self.key=="gpu"
        seen=current.seen if current else set()
        pieces=[]
        if gpu:
            if static.get("shader_cores") is not None:
                pieces.append(self.tr("Ядра ","Cores ")+fmt(static["shader_cores"]))
            if static.get("vram_total"):
                pieces.append("VRAM "+fmt(static["vram_total"]/1024,"GB",1))
        else:
            for field,uk,en in (("cores","Ядра ","Cores "),("threads","Потоки ","Threads ")):
                if static.get(field) is not None:
                    pieces.append(self.tr(uk,en)+fmt(static[field]))
        self.summary.setText("  ·  ".join(pieces))
        self.summary.setVisible(bool(pieces))
        fields=tuple(k for k in (f[2] for f in self.fields) if k in seen or values.get(k) is not None)
        self.place_fields(fields)
        self.info_title.setVisible(bool(fields) and not self.compact)
        for caption,cell,field,unit,places in self.fields:
            if field not in fields:
                continue
            value=values.get(field)
            text=fmt(value,unit,places) if value is not None else "…"
            cell.setToolTip(self.tr("Немає свіжого значення","No fresh reading") if value is None else "")
            if field=="clock" and value is not None:
                if values.get("bus_mhz") and values.get("multiplier"):
                    text+=f"   ({values['bus_mhz']:.2f} × {values['multiplier']:.1f})"
                elif values.get("max_clock"):
                    text+=self.tr("   (макс. ","   (max. ")+fmt(values["max_clock"],"MHz")+")"
            cell.setText(text)
        core_temps=values.get("core_temperatures") or ()
        external = not gpu and thermal_cpu_source(self.owner)=="coretemp"
        source_status = values.get("_alcpu_state")
        had_temp=bool(core_temps) if external else bool(current and current.count)
        live_temp=sample.temp if sample else None
        if external and not core_temps:
            live_temp=None
        if self.source_card:
            state=self.monitor.source_state
            missing=state not in (None,"checking") and live_temp is None and bool(model and model.values.get("amd"))
            show_source=(missing and not external) or bool(self.monitor.session.remote)
            self.source_card.setVisible(show_source)
            if show_source:
                self.source_card.set_state(state)
        primary=live_temp if had_temp else values.get("load")
        if primary is None and not had_temp and "load" not in seen:
            primary=values.get("clock")
            primary_unit,primary_label="MHz",self.tr("Частота","Frequency")
        else:
            primary_unit="°C" if had_temp else "%"
            if had_temp:
                primary_label=(self.tr("Температура ГП","GPU temperature") if gpu else
                               values.get("temp_kind",self.tr("Температура процесора","CPU temperature")) if
                               values.get("temp_source") in ("Libre Hardware Monitor","Hub · LibreHardwareMonitor / PawnIO") else
                               self.tr("Температура ядер","Core temperature") if live_temp is not None or (current and any(k.startswith("temperature:") for k in current.metrics)) else self.tr("Температура ЦП","CPU temperature"))
            else:
                primary_label=self.tr("Навантаження","Load")
        if external and had_temp:
            primary_label=self.tr("Найгарячіше виміряне ядро","Hottest measured core")
        if primary_unit=="°C":primary,primary_unit=temperature(primary,display_unit),"°"+display_unit
        self.live_mark.setText(fmt(primary,primary_unit,1 if external and had_temp else 0) if primary is not None else "…")
        self.live_caption.setText(primary_label if had_temp or primary is not None or "load" in seen else
                                  self.tr("Зчитуємо датчики" if not self.monitor.polled else "Немає даних",
                                          "Reading sensors" if not self.monitor.polled else "No readings"))
        sec_key,sec_unit,sec_label=("load","%",self.tr("Навантаження","Load")) if had_temp else (
            "clock","MHz",self.tr("Частота","Frequency"))
        secondary=values.get(sec_key)
        show_second=(sec_unit!=primary_unit and (sec_key in seen or secondary is not None))
        self.sub_mark.setVisible(show_second); self.sub_caption.setVisible(show_second)
        self.sub_mark.setText(fmt(secondary,sec_unit) if secondary is not None else "…")
        self.sub_caption.setText(sec_label)
        self.trace.refresh(current,had_temp)
        stop=static.get("stop" if gpu else "critical")
        show_power="power" in seen or values.get("power") is not None
        self.power.setVisible(show_power)
        self.power.setText(self.tr("Потужність","Power")+"   "+(fmt(values["power"],"W",1) if values.get("power") is not None else "…"))
        self.limit.setText(self.tr("Т крит.","T limit")+"   "+(fmt(temperature(stop,display_unit),"°"+display_unit) if stop is not None else ""))
        self.limit.setVisible(stop is not None)
        self.limit.setToolTip(self.tr("Поріг вимкнення","Shutdown threshold") if gpu else self.tr("Паспортна межа","Rated temperature limit"))

        items, rows=[], []
        def add(key,name,unit,reading,stats,load=None,with_load=False):
            if reading is None and not any(v is not None for v in stats):
                return
            items.append((key,name,unit,with_load))
            rows.append((reading,*stats,load))
        def metric(key,name,unit,load=None):
            reading=live_temp if key=="temp" else values.get(key)
            add(key,name,unit,reading,self.statistics(current,key),values.get(load) if load else None,
                bool(load and (load in seen or values.get(load) is not None)))
        has_core_temps=(bool(core_temps) if external else
                        any(k.startswith("temperature:") for k in (current.metrics if current else {})))
        # Keep temperatures and load distinct; never relabel package temperature as a core.
        if gpu:
            metric("temp",self.tr("ГП","GPU"),"°C","load")
            metric("mem_temp",self.tr("Пам’ять","Memory"),"°C","vram_load")
            metric("fan",self.tr("Вентилятор","Fan"),"%")
            metric("clock",self.tr("Частота ГП","GPU clock"),"MHz")
            metric("rpm",self.tr("Оберти","Fan speed"),"rpm")
        else:
            metric("tdie","Tdie","°C","load")
            metric("tctl_tdie","Tctl / Tdie","°C","load")
            metric("tctl","Tctl","°C","load")
            for i in range(8):
                metric(f"tccd{i}",f"CCD{i+1} (Tdie)","°C")
            if not has_core_temps and not any(values.get(k) is not None for k in ("tdie","tctl_tdie","tctl")):
                metric("load",self.tr("Увесь ЦП","Total CPU"),"%")
            for n in range(min(128,int(static.get("cores") or (len(model.cores) if model else 0)))):
                name=self.tr(f"Ядро #{n}",f"Core #{n}")
                actual=core_temps[n] if n<len(core_temps) else None
                load=sample.cores[n] if sample and n<len(sample.cores) else None
                lows=(current.core_load_stats.get(n,(None,None,0,0)) if current else (None,None,0,0))
                if has_core_temps:
                    add(n,name,"°C",actual,self.statistics(current,"temperature:"+str(n)),load,
                        lows[3]>0 or load is not None)
                else:
                    add(n,name,"%",load,(lows[0],lows[1],lows[2]/lows[3] if lows[3] else None))
        self.add_rows(tuple(items))
        # The load column is absent if none of these sensors reports related load.
        show_load=any(spec[3] for spec in items)
        for i,header in enumerate(self.headers):
            header.setVisible(bool(items) and (i!=5 or show_load))
        self.table.setColumnStretch(5,15 if show_load else 0)
        self.separator.setVisible(bool(items or show_power or stop is not None))
        self.data_title.setVisible(not self.compact and (self.separator.isVisible() or bool(items or show_power or stop is not None)))
        self.data_title.setText(self.tr("Датчики й статистика","Sensors and statistics") if not gpu and not had_temp else
                                self.tr("Температурні показники","Thermal readings"))
        # Named readings from the Ryzen companion are die/CCD temperature
        # only. Keep the current heading and row tooltips honest without a
        # new placeholder/banner or any change to validated telemetry.
        aggregate_only=(not gpu and not has_core_temps and
                        values.get("temp_source")=="Hub · LibreHardwareMonitor / PawnIO")
        if aggregate_only:
            self.data_title.setText(self.tr("Температури ЦП і навантаження ядер","CPU temperatures and per-core load"))
        for cells, spec, numbers in zip(self.rows, items, rows):
            physical_load=type(spec[0]) is int and spec[2]=="%"
            cells[0].setToolTip(self.tr("Навантаження фізичного ядра. Джерело не надає його окрему температуру.",
                                       "Physical core load. This source does not expose its individual temperature.")
                                if aggregate_only and physical_load else "")
            cell_unit="°"+display_unit if spec[2]=="°C" else spec[2]
            for i,(cell,value) in enumerate(zip(cells[1:],numbers)):
                cell.setVisible(i!=4 or show_load)
                if i<4 and spec[2]=="°C":value=temperature(value,display_unit)
                if i==4 and not spec[3]:
                    cell.setText("")
                else:
                    places=1 if external and type(spec[0]) is int and spec[2]=="°C" and i<4 else 0
                    cell.setText(fmt(value,"%" if i==4 else "",places) if value is not None else ("…" if i in (0,4) else ""))
            cells[0].setText(spec[1]+" · "+cell_unit)
        if not self.monitor.polled:
            note=self.tr("Зчитуємо показники…","Reading sensors…")
        elif model and not enough:
            note=self.tr("Немає свіжих вимірювань.","No recent measurements.")
        elif not sample:
            note=self.tr("Джерело датчиків поки недоступне.","Sensor source is not available yet.")
        elif not gpu and not had_temp:
            note=self.tr("Дані Windows. Джерело температури процесора не під’єднане.",
                         "Windows measurements. No CPU temperature source is connected.")
        else:
            note=values.get("temp_source") or values.get("source") or self.tr("Локальні датчики","Local sensors")
            if had_temp and live_temp is None:
                note+=self.tr("   ·   Очікуємо свіже значення","   ·   Waiting for a fresh measurement")
        if self.compact and not gpu and not had_temp and self.monitor.polled and sample:
            note=self.tr("Лише дані Windows · немає температури","Windows only · CPU temperature unavailable")
        if external:
            explanations={
                "snapshot":ALCPU_SOURCE,
                "offline":self.tr("Відкрийте встановлений Core Temp 1.21. Hub не запускає його сам.",
                                  "Open installed Core Temp 1.21. Hub does not start it."),
                "busy":self.tr("Закрийте інші монітори процесора.","Close other CPU monitors."),
                "switching":self.tr("Зачекайте, поки попередній датчик Hub завершить роботу.",
                                    "Wait for the previous Hub sensor to stop."),
                "invalid":self.tr("Core Temp не передає сумісних показників.","Core Temp is not publishing compatible readings."),
                "unsupported":self.tr("Перевірено для Ryzen 5 3600.","Verified for Ryzen 5 3600."),
                "unverified":self.tr("Не вдалося перевірити встановлений Core Temp 1.21.",
                                     "Could not verify installed Core Temp 1.21.")
            }
            note=explanations.get(source_status,note)
        self.note.setToolTip(self.tr(
            "Останні значення, опубліковані Core Temp. Джерело не вказує час вимірювання.",
            "Last values published by Core Temp. The source does not report measurement time."
        ) if external and source_status == "snapshot" else "")
        self.note.setText(note)
        self.note.setVisible(external or not self.compact or not sample or live_temp is None)
        if self.compact:
            self.title.setToolTip((model.name+"\n" if model else "")+note)



class Panel(QWidget):
    """One long-lived surface: docked, single detached, or combined detached."""
    def __init__(self,owner,key):
        super().__init__(owner.window)
        self.owner,self.key=owner,key
        self.order=("cpu","gpu")
        self.floating=self.glance=False
        self.dragger=DragController(self)
        self.content=self.columns=self.scroll=self.handle=None
        self.cards=[]
        self.glance_values={}
        self._geometry_timer=QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(100)
        self._geometry_timer.timeout.connect(self.adjust_screen)
        self._size_target=None
        self._morph=None
        self._placement=QVariantAnimation(self)
        self._placement.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._placement.setDuration(208)
        self._placement.valueChanged.connect(self.setGeometry)
        self._placement.finished.connect(self.commit_size)
        app=QApplication.instance()
        app.screenRemoved.connect(self.queue_screen_check)
        app.screenAdded.connect(self.track_screen)
        for screen in app.screens():
            self.track_screen(screen)
        self.setObjectName("Surface")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        self.pane=QVBoxLayout(self)
        self.pane.setContentsMargins(0,0,0,0)
        self.pane.setSizeConstraint(QBoxLayout.SizeConstraint.SetNoConstraint)
        self._previous_groups=()
        self.rail_join=RailJoin(self) if key=="thermal" else None
        self.afterglow=None
        self.cue=EdgeCue(self,owner)
        self.rebuild()
        self.hide()

    def tr(self,uk,en):
        return self.owner.text(uk,en)

    def groups(self):
        if self.key=="bundle":return self.order
        if self.key=="thermal":return tuple(k for k in ("cpu","gpu") if not self.owner.detached(k))
        return (self.key,)

    def caption(self):
        return {"cpu":self.tr("Процесор","Processor"), "gpu":self.tr("Відеокарта","Graphics"),
                "thermal":self.tr("Температури","Temperatures"), "bundle":"CPU + GPU"}[self.key]

    def rebuild(self):
        previous=self.pane.takeAt(0)
        if previous is not None:
            w=previous.widget()
            w.hide()
            w.deleteLater()
        self.cards=[]
        self.glance_values={}
        self.columns=None
        self.seam=None
        self.setProperty("widgetFace",self.floating)
        self.setStyleSheet(compact_skin(self.owner.theme,self.glance)+("""
            QWidget#FixedPanel {border-radius:12px;border:1px solid """+thermal_palette(self.owner.theme)[3]+""";
                              background:"""+thermal_palette(self.owner.theme)[0]+""";}
            QLabel#floatHeading {font:650 12px "Segoe UI";}
            QPushButton#glanceButton {margin:0;padding:2px 6px;}
        """) if self.floating else heat_skin(self.owner.theme))
        self.setWindowTitle("AI Sync Hub · "+self.caption())
        self.setWindowIcon(self.owner.window.windowIcon())
        if self.glance:
            self._make_glance()
            self.dragger.bind(self)
            return
        if self.floating:
            shell=QWidget(self)
            shell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
            shell.setObjectName("FixedPanel")
            self.pane.addWidget(shell)
            box=QVBoxLayout(shell)
            box.setContentsMargins(2,2,2,2);box.setSpacing(1)
            top=row(box,4)
            flag=label(self.caption(),"floatHeading")
            flag.setContentsMargins(6,0,0,0)
            top.addWidget(flag)
            self.handle=DragSurface(self)
            top.addWidget(self.handle,1)
            self.glance_button=button("",self.toggle_glance,
                                      self.tr("Компактний віджет","Compact widget"),"glanceButton")
            self.glance_button.glyph(self.owner,"widget")
            top.addWidget(self.glance_button)
            self.main_grip=None
            self.handle.setAccessibleDescription(self.tr("Ctrl+Enter повертає в Hub скрізь, де панель у фокусі.",
                                                         "Ctrl+Enter docks while the panel is focused."))
        else:
            box=self.pane
            self.handle=self.glance_button=self.main_grip=None
        self.scroll=HubPageScroll(self)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        box.addWidget(self.scroll,1)
        self.content=QWidget()
        self.content.setObjectName("Canvas")
        self.scroll.setWidget(self.content)
        body=QVBoxLayout(self.content)
        margin=2 if self.floating else 20
        body.setContentsMargins(margin,margin,margin,margin)
        body.setSpacing(1 if self.floating else 16)
        if not self.floating:
            body.addWidget(label(self.caption(),"title",True))
        self.columns=QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.columns.setSpacing(6 if self.floating else 12)
        body.addLayout(self.columns,0)
        self._docked_cards={}
        for name in (("cpu","gpu") if self.key=="thermal" else self.groups()):
            card=Metrics(self.owner,name,compact=self.floating)
            self.cards.append(card)
            if self.key=="thermal":self._docked_cards[name]=card
            self.columns.addWidget(card,1)
            if self.key in ("bundle","thermal") and self.seam is None:
                self.seam=Seam(self)
                self.columns.addWidget(self.seam,0)
        body.addStretch()
        if self.key=="thermal":self.sync_docked_cards()
        self.adjust_columns()
        self.redraw()
        if self.floating:self.dragger.bind(self)
        if self.cue.isVisible(): self.cue.raise_()

    def sync_docked_cards(self):
        """Keep metrics and plotted traces alive while docking; never retype/rebuild the page."""
        if self.key!="thermal" or self.columns is None:return
        active=self.groups()
        previous=self._previous_groups;self._previous_groups=active
        if self.afterglow is not None:
            self.afterglow.retire();self.afterglow=None
        if (previous==("cpu","gpu") and active==("cpu",) and self.seam is not None
                and self.seam.isVisible() and not self.owner.reduced):
            ghost=JoinAfterglow(self.seam);self.afterglow=ghost
            ghost.destroyed.connect(lambda *_:setattr(self,"afterglow",None) if self.afterglow is ghost else None)
        for key,w in self._docked_cards.items():w.setVisible(key in active)
        self.cards=[self._docked_cards[k] for k in active]
        if self.seam:
            self.seam.setVisible(bool(active) and active!=("cpu",))
            # CPU | GPU when both are present. Single card keeps a reachable
            # trailing grab seam rather than leaving a button or an empty column.
            if active==("gpu",):
                self.columns.removeWidget(self.seam)
                self.columns.addWidget(self.seam,0)
            elif len(active)==2 and self.columns.indexOf(self.seam)!=1:
                self.columns.removeWidget(self.seam)
                self.columns.insertWidget(1,self.seam,0)
        self.adjust_columns();self.redraw()
        if self.rail_join:self.rail_join.sync()

    def _make_glance(self):
        self.main_grip=None  # a widget has exactly one button
        self.content=self.scroll=QWidget()
        self.content.setObjectName("MiniCanvas")
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        self.pane.addWidget(self.content)
        body=QVBoxLayout(self.content)
        body.setContentsMargins(10,5,10,7);body.setSpacing(3)
        top=row(body,3)
        badge=label(self.caption() if self.key=="bundle" else self.key.upper(),"miniBadge")
        top.addWidget(badge)
        self.handle=DragSurface(self)
        top.addWidget(self.handle,1)
        self.glance_button=button("",self.toggle_glance,self.tr("Розгорнути · Esc","Expand · Esc"),"glanceButton")
        self.glance_button.glyph(self.owner,"expand")
        top.addWidget(self.glance_button)
        for index,group in enumerate(self.groups()):
            if index==1 and self.key=="bundle":
                self.seam=Seam(self,False)
                body.addWidget(self.seam)
            line=row(body,5)
            name=label(group.upper(),"miniName")
            name.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            reading=label("…","miniCpu" if group=="cpu" else "miniGpu")
            reading.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(name,1);line.addWidget(reading)
            self.glance_values[group]=(name,reading)
        self.redraw()
        if self.cue.isVisible(): self.cue.raise_()

    def adjust_columns(self):
        if self.columns is None:return
        width=self._size_target.width() if self.floating and self._size_target is not None else self.width()
        wide=((self.key=="thermal" and len(self.groups())==1) or (len(self.groups())==2 and width>=(672 if self.floating else 856)))
        geometry=QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        changed=geometry!=self.columns.direction()
        if changed:self.columns.setDirection(geometry)
        if self.seam is not None and self.seam.horizontal!=wide:
            self.seam.orient(wide)
            changed=True
        if changed:
            self.content.layout().activate()
            self.content.updateGeometry()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.adjust_columns()
        if self.cue.isVisible():self.cue.follow()
        if self._morph is not None:self._morph.follow()

    def showEvent(self,event):
        super().showEvent(event)
        self.redraw()
        self.owner.monitor.wake()
        if self.key=="thermal" and "cpu" in self.groups():
            self.owner.monitor.check_cpu_source()

    def hideEvent(self,event):
        if self.rail_join:self.rail_join.hide()
        if self.afterglow is not None:
            self.afterglow.retire();self.afterglow=None
        super().hideEvent(event)

    def changeEvent(self,event):
        super().changeEvent(event)
        if self.floating and not self.isMinimized() and not self.owner.closing and event.type()==QEvent.Type.WindowStateChange:
            if self.isMaximized() or self.isFullScreen():
                self.setWindowState(Qt.WindowState.WindowNoState)
            self.queue_screen_check()

    def closeEvent(self,event):
        if self.floating and not self.owner.closing and not getattr(self.owner.window,"_quitting",False):
            event.ignore()
            self.owner.dock(self.key)
            return
        super().closeEvent(event)

    def route_targets(self):
        from route_motion import layout_nodes
        labels=[w for w in layout_nodes(self.content.layout()) if isinstance(w,QLabel)] if self.content else []
        return labels+self.cards

    def reveal(self):
        if self.owner.reduced or not self.isVisible() or not self.floating:return
        # Unchanged detached-window behavior; route entry never touches an HWND.
        anim=QVariantAnimation(self)
        anim.setDuration(143);anim.setStartValue(.75);anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(self.setWindowOpacity)
        anim.finished.connect(anim.deleteLater)
        anim.start()

    def redraw(self):
        for card in self.cards:
            card.render()
        for group,(name,live) in self.glance_values.items():
            stat=self.owner.monitor.stats.get(self.owner.monitor.selected[group])
            sample=stat.latest if stat and not stat.stale(time.monotonic(),self.owner.monitor.interval) else None
            vals=sample.values if sample else {}
            reading=sample.temp if sample else None
            device=stat.latest.name if stat and stat.latest else group.upper()
            name.setToolTip(device)
            import re
            short=re.sub(r"^(?:AMD |NVIDIA |Intel\(R\) )","",device)
            short=re.sub(r"\s+\d+-Core Processor$","",short)
            sub=vals.get("load" if group=="cpu" else "fan")
            unit=thermal_prefs(self.owner)[0]
            first=fmt(temperature(reading,unit),"°"+unit) if reading is not None else fmt(vals.get("clock"),"MHz") if group=="cpu" else "—"
            second=fmt(sub,"%")
            part=self.tr("Зав.","Load") if group=="cpu" else self.tr("Вент.","Fan")
            if first=="—" and second=="—":
                text=self.tr("Немає свіжих даних","No fresh readings") if self.owner.monitor.polled else self.tr("Зчитуємо…","Waiting…")
            else:
                text=" · ".join(t for t in (first, (part+" " if reading is not None else "")+second if second!="—" else second) if t!="—")
                if live.fontMetrics().horizontalAdvance(text)>143 and second!="—":
                    text=" ".join(t for t in (first,second) if t!="—")
            max_name=max(22,self.width()-29-live.fontMetrics().horizontalAdvance(text))
            name.setText(name.fontMetrics().elidedText(short,Qt.TextElideMode.ElideRight,max_name))
            live.setText(text)
            live.setToolTip(self.tr("Температура й завантаження","Temperature and load") if group=="cpu" and reading is not None else
                            self.tr("Частота й завантаження","Clock and load") if group=="cpu" else
                            self.tr("Температура й вентилятор","Temperature and fan"))

    def track_screen(self,screen):
        screen.availableGeometryChanged.connect(self.queue_screen_check)
        screen.logicalDotsPerInchChanged.connect(self.queue_screen_check)
        self.queue_screen_check()

    def queue_screen_check(self,*args):
        if self.floating and not self.owner.closing:self._geometry_timer.start()

    def adjust_screen(self):
        if not self.floating or self.owner.closing:return
        if self.dragger.anchor is not None:return
        if self._placement.state()==self._placement.State.Running:return
        display=screen_at(self.geometry().center(),self.screen())
        self.place_widget(self.pos(),display,True)

    def full_size(self,space):
        cpu=self.owner.monitor.stats.get(self.owner.monitor.selected["cpu"])
        cores=cpu.latest.values.get("cores") if cpu and cpu.latest else 6
        return donor_size(self.groups(),cores,space)

    def preferred(self,screen):
        work=work_area(screen)
        return mini_size(self.groups(),work) if self.glance else self.full_size(work)

    def start_floating(self,point,screen,mini):
        self.hide()
        self.floating=True
        self.glance=mini
        # Both states use the same native HWND from this point. No title bar on the widget;
        # the full pane provides a native-painted drag handle and keyboard-accessible controls.
        flags=Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint|Qt.WindowType.NoDropShadowWindowHint
        self.setParent(None,flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True)
        self.rebuild()
        self.place_widget(point,screen,mini)
        self.show()
        qwin=self.windowHandle()
        if qwin:qwin.screenChanged.connect(self.queue_screen_check)

    def target_rect(self,point,screen,snap=False,moving=False):
        work=work_area(screen)
        dim=self.preferred(screen)
        if self.glance and snap:
            others=[w.geometry() for w in self.owner.frames.values() if w is not self and w.floating and
                    w.glance and w.isVisible() and not w.isMinimized()]
            from .thermal_geometry import snap_desktop
            point=snap_desktop(point,dim,screen,others)
        elif moving:
            # Allow the surface to cross monitors while grabbing it, but keep its draggable
            # header in reach even if the other edge briefly hangs outside the monitor.
            reach=max(1,min(26,dim.width()//4))
            point=QPoint(max(work.left()+reach-dim.width(),min(point.x(),work.right()-reach)),
                         max(work.top()-1,min(point.y(),work.bottom()-21)))
        else:
            point=safe_point(point,dim,work)
        return QRect(point,dim)

    def float_move(self,point,cursor):
        screen=screen_at(cursor,self.screen())
        self.place_widget(point,screen,False,True)

    def place_widget(self,point,screen=None,snap=False,moving=False):
        if not self.floating or self.owner.closing:return
        screen=screen or self.screen() or QApplication.primaryScreen()
        self._placement.stop()
        self._size_target=None
        self._clear_morph()
        box=self.target_rect(point,screen,snap and self.glance,moving)
        if self.size()!=box.size():self.setFixedSize(box.size())
        if self.geometry()!=box:self.move(box.topLeft())

    def capture_surface(self):
        if self.owner.reduced or not self.isVisible():return None
        return self.grab()

    def _clear_morph(self):
        cover=self._morph
        self._morph=None
        if cover is not None:
            if cover.motion is not None:cover.motion.stop()
            cover.hide()
            cover.deleteLater()

    def tween_to(self,box,*,picture=None,edge="right"):
        self._placement.stop()
        self._clear_morph()
        self._size_target=box
        self.adjust_columns()
        if picture is not None and not picture.isNull() and not self.owner.reduced and box!=self.geometry():
            self._morph=FrozenSurface(self,picture,edge,QColor(thermal_palette(self.owner.theme)[0]))
        if self.owner.reduced or not self.isVisible() or box==self.geometry():
            self.commit_size()
            return
        self.setMinimumSize(0,0);self.setMaximumSize(16777215,16777215)
        with QSignalBlocker(self._placement):
            self._placement.setCurrentTime(0)
            self._placement.setStartValue(self.geometry())
            self._placement.setEndValue(box)
        self._placement.start()

    def commit_size(self):
        if self._size_target is None:return
        box=self._size_target
        self._size_target=None
        self.setFixedSize(box.size())
        self.move(box.topLeft())
        if self._morph is not None:self._morph.fade(self._clear_morph)

    def toggle_glance(self):
        if not self.floating or self.owner.closing:return
        self.owner.clear_target()
        picture=self.capture_surface()
        self.glance=not self.glance
        screen=self.screen()
        box=self.target_rect(self.pos(),screen,self.glance)
        self.rebuild()
        self.redraw()
        self.tween_to(box,picture=picture)
        self.handle.setFocus(Qt.FocusReason.OtherFocusReason)

    def keyPressEvent(self,e):
        if self.floating and not e.isAutoRepeat():
            if e.key()==Qt.Key.Key_Escape and self.dragger.cancel():e.accept();return
            if e.key()==Qt.Key.Key_Escape and self.glance:self.toggle_glance();e.accept();return
            if e.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter) and e.modifiers()&Qt.KeyboardModifier.ControlModifier:
                if e.modifiers()&Qt.KeyboardModifier.ShiftModifier:self.owner.keyboard_join_split(self)
                else:self.owner.dock(self.key)
                e.accept();return
        super().keyPressEvent(e)
