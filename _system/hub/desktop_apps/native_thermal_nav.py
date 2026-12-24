"""Only a real stable and visible Windows child may request sensor consent.

The bundled local renderer reports the appearance of its reserved sortable rail
slot. It cannot arm or request UAC. Physical down/up in that exact owned HWND
is independently checked during Windows dispatch; no app/global input hook.
"""
from __future__ import annotations
import ctypes as c
import math,time
from ctypes import wintypes as w
from PySide6.QtCore import QObject,Qt,QPoint,QRect,QTimer,QEvent
from PySide6.QtWidgets import QApplication
from .native_thermal_input import Gesture,WinInput,input_kind,own_hit
from .sensor_consent import foreground

LRES=c.c_ssize_t
UINTPTR=c.c_size_t
CALLBACK=(c.WINFUNCTYPE if hasattr(c,"WINFUNCTYPE") else c.CFUNCTYPE)(
    LRES,w.HWND,w.UINT,UINTPTR,LRES,UINTPTR,UINTPTR)
STYLE=0x44000000  # WS_CHILD | WS_CLIPSIBLINGS
LAYERED=0x00080000
# Alpha=0 lets input fall through. One of 255 reserves the genuine hit target
# without showing another control. Its visible/accessibility representation is DOM.
INPUT_ALPHA=1

class PAINT(c.Structure):
    _fields_=[("hdc",w.HDC),("erase",w.BOOL),("rect",w.RECT),
              ("restore",w.BOOL),("update",w.BOOL),("reserved",c.c_byte*32)]
class TRACK(c.Structure):
    _fields_=[("size",w.DWORD),("flags",w.DWORD),("hwnd",w.HWND),("delay",w.DWORD)]

def _api(dll,name,result,*signature):
    method=getattr(dll,name)
    method.restype=result
    method.argtypes=signature
    return method

class Windows:
    def __init__(self):
        u,m,k=(c.WinDLL(name+".dll",winmode=0x800) for name in ("user32","comctl32","kernel32"))
        self.create=_api(u,"CreateWindowExW",w.HWND,w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,
                         c.c_int,c.c_int,c.c_int,c.c_int,w.HWND,w.HMENU,w.HINSTANCE,c.c_void_p)
        self.module=_api(k,"GetModuleHandleW",w.HMODULE,w.LPCWSTR)
        self.destroy=_api(u,"DestroyWindow",w.BOOL,w.HWND)
        self.move=_api(u,"SetWindowPos",w.BOOL,w.HWND,w.HWND,c.c_int,c.c_int,c.c_int,c.c_int,w.UINT)
        self.visibility=_api(u,"ShowWindow",w.BOOL,w.HWND,c.c_int)
        self.sub=_api(m,"SetWindowSubclass",w.BOOL,w.HWND,CALLBACK,UINTPTR,UINTPTR)
        self.remove=_api(m,"RemoveWindowSubclass",w.BOOL,w.HWND,CALLBACK,UINTPTR)
        self.forward=_api(m,"DefSubclassProc",LRES,w.HWND,w.UINT,UINTPTR,LRES)
        self.begin=_api(u,"BeginPaint",w.HDC,w.HWND,c.POINTER(PAINT))
        self.end=_api(u,"EndPaint",w.BOOL,w.HWND,c.POINTER(PAINT))
        self.active=_api(u,"GetForegroundWindow",w.HWND)
        self.track=_api(u,"TrackMouseEvent",w.BOOL,c.POINTER(TRACK))
        self.opacity=_api(u,"SetLayeredWindowAttributes",w.BOOL,w.HWND,w.DWORD,w.BYTE,w.DWORD)
        self.pointer=_api(u,"GetCursorPos",w.BOOL,c.POINTER(w.POINT))
        self.capture=_api(u,"SetCapture",w.HWND,w.HWND)
        self.captured=_api(u,"GetCapture",w.HWND)
        self.release=_api(u,"ReleaseCapture",w.BOOL)

    def position(self):
        point=w.POINT()
        if self.pointer(c.byref(point)):return (point.x,point.y)
        return None

def nav_geometry(packet,width,height,collapsed,kind="main"):
    """Pure bounds gate. The grip is excluded from the declared owned HWND."""
    if collapsed or type(packet) is not list or len(packet)!=11:return None
    if not all(type(v) in (float,int) and abs(v)<20000 and math.isfinite(v) for v in packet):return None
    x,y,w,h,top,bottom,side,viewport_x,viewport_y,slot,size=packet
    if kind=="toggle":
        if not (slot==int(slot) and size==int(size) and 0<=slot<size<=20 and
                abs(viewport_x-width)<=6 and abs(viewport_y-height)<=6 and
                155<=side<=min(280,width) and 105<=x and x+w<=side-2 and
                18<=w<=29 and 21<=h<=45 and 41<=top<=126 and
                44<=y and y>=top-.25 and bottom<=height-25 and y+h<=bottom+.25):
            return None
        return x,y,w,h
    if kind in ("readings","settings"):
        expected=0 if kind=="readings" else 1
        if not (slot==expected and size==2 and abs(viewport_x-width)<=6 and abs(viewport_y-height)<=6 and
                155<=side<=min(280,width) and 16<=x<=64 and 80<=w<=side-x-2 and
                28<=h<=38 and 41<=top<=126 and y>=top+30 and
                bottom<=height-25 and y+h<=bottom+.25):
            return None
        return x,y,w,h
    if kind!="main":return None
    if not (slot==int(slot) and size==int(size) and 0<=slot<size<=20):return None
    if not (abs(viewport_x-width)<=6 and abs(viewport_y-height)<=6 and
            155<=side<=min(280,width) and 3<=x<=30 and 92<=w<=side-x-12 and
            30<=h<=45 and 41<=top<=126 and 44<=y and y>=top-.25 and
            bottom<=height-25 and y+h<=bottom+.25):
        return None
    return x,y,w,h

def bound_child_packet(parent,packet,width,height,collapsed,kind):
    primary=nav_geometry(parent,width,height,collapsed)
    child=nav_geometry(packet,width,height,collapsed,kind)
    if not (primary and child and parent[4:9]==packet[4:9]):return []
    x,y,w,h=child
    bottom=primary[1]+primary[3]
    delta=y-bottom
    gap=(0,22) if kind=="readings" else (28,72)
    if not (primary[0]+7<=x<=primary[0]+48 and gap[0]<=delta<=gap[1]):return []
    return packet

def bound_toggle_packet(parent,packet,width,height,collapsed):
    primary=nav_geometry(parent,width,height,collapsed)
    arrow=nav_geometry(packet,width,height,collapsed,"toggle")
    if not (primary and arrow and parent[4:]==packet[4:]):return []
    x,y,w,h=arrow
    if not (17<=x-(primary[0]+primary[2])<=42 and y>=primary[1]-.25 and
            y+h<=primary[1]+primary[3]+.25):
        return []
    return packet

def viewport_nav_geometry(window,packet,collapsed,kind="main"):
    """Local Qt viewport origin, not an offset supplied by the web renderer."""
    view=getattr(window,"view",None)
    if view is None or view.window() is not window or view.isHidden():return None
    origin=view.mapTo(window,QPoint(0,0))
    if not window.rect().contains(QRect(origin,view.size())):return None
    local=nav_geometry(packet,view.width(),view.height(),collapsed,kind)
    if local is None:return None
    x,y,w,h=local
    return x+origin.x(),y+origin.y(),w,h

class NativeThermalNav(QObject):
    def __init__(self,owner,kind="main"):
        super().__init__(owner)
        self.kind=kind
        self.owner=owner
        self.win=owner.window
        self.api=Windows()
        self.hwnd=self.host_hwnd=0
        self.enabled=False
        self.shown=False
        self.hover=self.pressed=False
        self.capture_active=False
        self.failed=False
        self.last_rect=None
        self.proof=Gesture()
        self.ffi=CALLBACK(self._message)
        self.packet=[]
        self.posed=None
        self.generation=0
        self.changed=0.0
        self.mouse_start=None
        self.turn=QTimer(self)
        self.turn.setSingleShot(True)
        self.turn.setTimerType(Qt.TimerType.PreciseTimer)
        self.turn.setInterval(190)
        self.turn.timeout.connect(self.sync)
        self.delay=QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(60)
        self.delay.timeout.connect(self.sync)
        self.win.installEventFilter(self)

    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show,QEvent.Type.WindowStateChange):
            self.sync()
        elif event.type() in (QEvent.Type.Hide,QEvent.Type.Close,QEvent.Type.WindowDeactivate):
            # Focusing an owned Win32 child can produce a Qt deactivation
            # while the same top-level HWND still owns actual foreground.
            if event.type()!=QEvent.Type.WindowDeactivate or self.api.active()!=self.host_hwnd:
                self.revoke()
                self.show(False)
        elif event.type()==QEvent.Type.WindowActivate:
            self.sync()
        elif event.type() in (QEvent.Type.WinIdChange,QEvent.Type.ScreenChangeInternal):
            self.delay.start()
        return False

    def revoke(self):
        self.generation+=1
        self.posed=None
        self._cancel_pointer()
        if self.kind=="main":self.owner.clear_main_native_gesture()
        else:self.owner.clear_child_native_gesture(self.kind)

    def offer_slot(self,packet):
        packet=packet if type(packet) is list else []
        if packet!=self.packet:
            # Route/layout transitions change surrounding rail/viewport bounds
            # without changing the protected button. Validate BOTH packets
            # against current bounds. Only the identical visible hit rectangle
            # and ordinal can retain the receipt; coverage still revokes it.
            current=self.packet
            self.packet=packet
            a=viewport_nav_geometry(self.win,current,self.owner.collapsed,self.kind)
            b=viewport_nav_geometry(self.win,packet,self.owner.collapsed,self.kind)
            if a is not None and a==b and current[-2:]==packet[-2:] and not self.owner.covered:
                self.sync()
                return
            self.changed=time.monotonic()
            self.revoke()
            self.show(False)
            self.turn.start()
        self.sync()

    def authoritative(self,generation,ui=True):
        # Read-only Python state for the commit worker; Qt/window/foreground checks
        # are done on the UI thread and independently by Win32 inside the UAC handoff.
        base=(generation is not None and generation==self.generation and
              self.shown and self.posed is not None and not self.owner.covered and
              self.hwnd!=0 and time.monotonic()-self.changed>=.18)
        return bool(base and (not ui or self.api.active()==self.host_hwnd))

    def sync(self):
        w=self.win
        if self.owner.closing or self.failed:return
        slot=viewport_nav_geometry(w,self.packet,self.owner.collapsed,self.kind)
        if slot is None or self.owner.covered:
            if self.shown:self.revoke()
            self.show(False)
            return
        remaining=.18-(time.monotonic()-self.changed)
        if remaining>0:
            if self.shown:self.revoke()
            self.show(False)
            if not self.turn.isActive():
                self.turn.start(max(2,math.ceil(remaining*1000)+2))
            return
        ready=(self.owner.host._local(self.owner.page.url()) and w.isVisible() and
               not w.isMinimized() and not getattr(w,"_warming",False))
        if not ready:
            if self.shown:self.revoke()
            self.show(False)
            return
        if getattr(w,"_veil",None) is not None:
            self.show(False)
            self.delay.start()
            return
        if not self.hwnd:
            self.host_hwnd=int(w.effectiveWinId() or 0)
            if not self.host_hwnd:return
            handle=self.api.create(LAYERED,"STATIC","",STYLE,0,0,1,1,
                                   self.host_hwnd,None,self.api.module(None),None)
            if not handle or not self.api.opacity(handle,0,INPUT_ALPHA,2) or not self.api.sub(handle,self.ffi,411,0):
                if handle:self.api.destroy(handle)
                self.failed=True
                return
            self.hwnd=handle
        self.enabled=True
        factor=max(.5,w.devicePixelRatioF())
        rect=tuple(round(v*factor) for v in slot)
        if rect!=self.last_rect:
            self.revoke()
            self.last_rect=rect
            if not self.api.move(self.hwnd,None,*rect,0x10):
                self.last_rect=None
                self.show(False);return
        self.posed=rect
        self.show(not self.owner.covered)
        self.redraw()

    def show(self,visible):
        if self.hwnd and self.shown!=visible:
            self.shown=visible
            self.api.visibility(self.hwnd,8 if visible else 0) # SW_SHOWNA / SW_HIDE
        if not visible:
            if self.hover:self.hover=False;self.web_hover(False)
            self._cancel_pointer()

    def web_hover(self,on):
        # Presentation only, no input or authorization path from the renderer.
        if not self.owner.closing and self.owner.host._local(self.owner.page.url()):
            suffix="" if self.kind=="main" else "-"+self.kind
            self.owner.host._evaluate('document.documentElement.toggleAttribute("data-thermal-nhover'+suffix+'",'+('true' if on else 'false')+')')

    def redraw(self):
        # Native surface is only a hit target; the web row owns every pixel.
        pass

    def _cancel_pointer(self,release=True):
        was=self.capture_active
        self.capture_active=False
        self.mouse_start=None
        self.pressed=False
        self.proof.clear()
        if release and was and self.hwnd and self.api.captured()==self.hwnd:
            self.api.release()

    def _mouse_down(self,hwnd):
        evidence=input_kind()
        self._cancel_pointer()
        serial=self.generation
        pt=self.api.position()
        if (not own_hit(hwnd,2) or pt is None or evidence!=(2,1) or
                not self.authoritative(serial) or not foreground(self.host_hwnd)):
            return
        self.api.capture(hwnd)
        self.capture_active=self.api.captured()==hwnd
        if not self.capture_active or not self.authoritative(serial):return
        self.mouse_start=pt
        self.pressed=True
        self.proof.observe(WinInput(hwnd,2,True,1),self.hwnd,(2,1),True,True)

    def _mouse_up(self,hwnd):
        evidence=input_kind()
        serial=self.generation
        exact=own_hit(hwnd,2)
        pt=self.api.position()
        moved=(pt is None or self.mouse_start is None or
               sum(abs(a-b) for a,b in zip(pt,self.mouse_start))>=
               max(9,round(QApplication.startDragDistance()*self.win.devicePixelRatioF())))
        active=(self.capture_active and self.api.captured()==hwnd and not moved and
                self.authoritative(serial) and foreground(self.host_hwnd))
        allowed=self.proof.observe(WinInput(hwnd,2,False,1),self.hwnd,evidence,active,exact)
        # WM_CAPTURECHANGED from our own ReleaseCapture may reenter this
        # subclass; atomically clear pointer bookkeeping before doing that.
        self._cancel_pointer()
        if exact:
            kind=getattr(self,"kind","main")
            def release_click():
                verified=allowed and self.authoritative(serial)
                if kind=="main":self.owner.activate_thermal_native(verified,serial)
                elif kind=="toggle":self.owner.activate_thermal_native(verified,serial,kind)
                else:self.owner.activate_thermal_child(verified,serial,kind)
            QTimer.singleShot(0,release_click)

    def _message(self,hwnd,msg,wp,lp,uid,ref):
        try:
            if msg==0x000F: # WM_PAINT: nothing beneath the visible DOM row is painted here
                p=PAINT()
                if self.api.begin(hwnd,c.byref(p)):self.api.end(hwnd,c.byref(p))
                return 0
            if msg==0x0014:return 1
            if msg==0x0084:return 1 # WM_NCHITTEST: HTCLIENT, not a default STATIC hit-through
            if msg==0x0021:return 3 if self.api.active()==self.host_hwnd else 1
            if msg==0x02A3:
                if self.hover:self.hover=False;self.web_hover(False)
                if self.capture_active and not own_hit(hwnd,2):self._cancel_pointer()
                return 0
            if msg==0x0200 and self.shown:
                actually_here=own_hit(hwnd,2)
                if not self.hover and actually_here:
                    self.hover=True;self.web_hover(True)
                    t=TRACK(c.sizeof(TRACK),2,hwnd,0)
                    self.api.track(c.byref(t))
                if self.capture_active and not actually_here:
                    self._cancel_pointer()
                return 0
            if msg in (0x0201,0x0203):
                if self.shown:self._mouse_down(hwnd)
                return 0
            if msg==0x0202:
                if self.shown:self._mouse_up(hwnd)
                return 0
            if msg in (0x001F,0x0215): # actual unused cancellation/foreign capture
                self._cancel_pointer(release=False)
                return 0
        except Exception:
            self._cancel_pointer()
            if msg in (0x0201,0x0202,0x0203):return 0
        return self.api.forward(hwnd,msg,wp,lp)

    def dispose(self):
        self.delay.stop()
        self.turn.stop()
        self.win.removeEventFilter(self)
        self._cancel_pointer()
        if self.hwnd:
            self.api.remove(self.hwnd,self.ffi,411)
            self.api.destroy(self.hwnd)
            self.hwnd=0
