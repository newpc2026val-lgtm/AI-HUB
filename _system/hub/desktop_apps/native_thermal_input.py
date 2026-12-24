"""Window-local input evidence for one visible native Qt navigation control.

No low-level or global keyboard/mouse hooks. Native input is checked while
dispatching the Windows message, not later inside a mapped WebEngine event.
"""
from __future__ import annotations
from dataclasses import dataclass
import os,time

def input_kind():
    """Return Windows' reported device and origin, or (0,0) on no evidence."""
    if os.name!="nt":return (0,0)
    try:
        import ctypes as ct
        from ctypes import wintypes as wt
        class Source(ct.Structure):
            _fields_=[("device",ct.c_int),("origin",ct.c_int)]
        state=Source()
        u=ct.WinDLL("user32.dll",use_last_error=True,winmode=0x800)
        call=u.GetCurrentInputMessageSource
        call.argtypes=(ct.POINTER(Source),)
        call.restype=wt.BOOL
        return (state.device,state.origin) if call(ct.byref(state)) else (0,0)
    except (AttributeError,OSError,ValueError):return (0,0)

def own_hit(hwnd, device):
    """Check expected HWND under pointer/focus; helper also verifies local foreground."""
    if os.name!="nt" or not hwnd:return False
    try:
        import ctypes as ct
        from ctypes import wintypes as wt
        u=ct.WinDLL("user32.dll",use_last_error=True,winmode=0x800)
        if device==1:
            u.GetFocus.argtypes=();u.GetFocus.restype=wt.HWND
            return u.GetFocus()==hwnd
        where=wt.POINT()
        u.GetCursorPos.argtypes=(ct.POINTER(wt.POINT),);u.GetCursorPos.restype=wt.BOOL
        u.WindowFromPoint.argtypes=(wt.POINT,);u.WindowFromPoint.restype=wt.HWND
        return bool(u.GetCursorPos(ct.byref(where)) and u.WindowFromPoint(where)==hwnd)
    except (AttributeError,OSError,ValueError):return False

@dataclass(frozen=True)
class WinInput:
    hwnd:int
    device:int
    press:bool
    key:int
    repeated:bool=False

def decode_message(kind, pointer):
    if os.name!="nt" or bytes(kind)!=b"windows_generic_MSG":return None
    try:
        from ctypes import wintypes as wt
        m=wt.MSG.from_address(int(pointer))
        msg=int(m.message)
        if msg in (0x0201,0x0202):
            return WinInput(int(m.hwnd or 0),2,msg==0x0201,1)
        if msg in (0x0100,0x0101) and m.wParam in (0x0d,0x20):
            return WinInput(int(m.hwnd or 0),1,msg==0x0100,int(m.wParam),bool(msg==0x0100 and m.lParam&0x40000000))
    except (TypeError,ValueError,OverflowError):pass
    return None

class Gesture:
    def __init__(self):self.receipt=None

    def clear(self):self.receipt=None

    def observe(self,event,hwnd,evidence,foreground,hit,now=None):
        now=time.monotonic() if now is None else now
        if event is None:return False
        if event.hwnd!=hwnd or event.device not in (1,2) or not foreground or not hit or evidence!=(event.device,1):
            self.clear()
            return False
        if event.press:
            if not event.repeated:self.receipt=(event.device,event.key,now)
            return False
        armed=self.receipt
        self.clear()
        return bool(armed is not None and (event.device,event.key)==armed[:2] and 0<=now-armed[2]<=3.)
