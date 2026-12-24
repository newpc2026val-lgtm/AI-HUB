"""Narrow Windows accessibility adapter.

No system hooks, clipboard, general keys, raw CDP, browser document, or address
field access. Each scan has exactly one user-selected window. Actions require an explicit preview: calculator keys, the native New Tab button,
or a reversible placement of a normal selected window.
No command line, shortcuts, or user-provided automation IDs are accepted.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from contextlib import contextmanager
import ctypes as C, ctypes.wintypes as W
import os, re, time, uuid, threading
from .engine import CALC, Problem, SECRET, clean

@dataclass(frozen=True)
class Target:
    kind:str
    hwnd:int
    pid:int
    born:int
    container:int
    label:str

@dataclass(frozen=True)
class Ref:
    key:str
    label:str
    rect:tuple[int,int,int,int]
    branch:tuple=()
    native_tab:bool=False

class Cancel:
    def __init__(self,stop,seconds=3.8):
        self.stop=stop
        self.until=time.monotonic()+seconds
    def check(self):
        if self.stop.is_set():raise Problem('cancel')
        if time.monotonic()>self.until:raise Problem('timeout')

def _trusted(path):
    """Only protected default Windows locations. Browser actions are limited to native toolbar controls."""
    p=Path(path)
    if not p.is_absolute() or p.resolve()!=p:return ''
    if os.name!='nt':return ''
    import win32api
    if p.drive.casefold()!=Path(win32api.GetWindowsDirectory()).drive.casefold():return ''
    s=p.as_posix().casefold()
    if re.fullmatch(r'[a-z]:/program files/windowsapps/microsoft\.windowscalculator_[a-z0-9._-]+__8wekyb3d8bbwe/calculatorapp\.exe',s):return 'calc'
    if re.fullmatch(r'[a-z]:/windows/system32/applicationframehost\.exe',s):return 'frame'
    if re.fullmatch(r'[a-z]:/program files( \(x86\))?/google/chrome/application/chrome\.exe',s):return 'chrome'
    if re.fullmatch(r'[a-z]:/program files( \(x86\))?/microsoft/edge/application/msedge\.exe',s):return 'edge'
    if re.fullmatch(r'[a-z]:/(?:windows/(?:system32/)?|program files/windowsapps/microsoft\.windowsnotepad_[a-z0-9._-]+__8wekyb3d8bbwe/notepad/)notepad\.exe',s):return 'notepad'
    return ''

def _proc(hwnd):
    import win32api,win32security,win32process
    pid=win32process.GetWindowThreadProcessId(hwnd)[1]
    if not pid or pid==os.getpid():raise Problem('target')
    hand=win32api.OpenProcess(0x1000,False,pid)
    try:
        token=win32security.OpenProcessToken(hand,8)
        try:
            if win32security.GetTokenInformation(token,win32security.TokenElevation):raise Problem('target')
        finally:token.Close()
        k=C.WinDLL('kernel32',use_last_error=True)
        n=W.DWORD(4096);buf=C.create_unicode_buffer(4096)
        if not k.QueryFullProcessImageNameW(W.HANDLE(int(hand)),0,buf,C.byref(n)):raise Problem('target')
        name=buf.value
        if Path(name).name.lower() not in ('calculatorapp.exe','notepad.exe','msedge.exe','chrome.exe','applicationframehost.exe'):raise Problem('target')
        kind=_trusted(name)
        if not kind:raise Problem('target')
        if kind=='calc':
            appid=C.create_unicode_buffer(140);amount=W.UINT(140)
            if k.GetPackageFamilyName(W.HANDLE(int(hand)),C.byref(amount),appid)!=0 or appid.value.casefold()!='microsoft.windowscalculator_8wekyb3d8bbwe':
                raise Problem('target')
        token_time=C.c_uint64()
        a,b,c=C.c_uint64(),C.c_uint64(),C.c_uint64()
        if not k.GetProcessTimes(W.HANDLE(int(hand)),C.byref(token_time),C.byref(a),C.byref(b),C.byref(c)):raise Problem('target')
        return (kind,pid,token_time.value)
    finally:hand.Close()

def _window(hwnd):
    import win32gui as wg
    if not wg.IsWindow(hwnd) or not wg.IsWindowVisible(hwnd) or wg.IsIconic(hwnd):raise Problem('target')
    container=hwnd
    kind,pid,born=_proc(hwnd)
    if kind=='frame':
        found=[]
        def child(h,arg):
            if wg.GetClassName(h)=='Windows.UI.Core.CoreWindow' and wg.IsWindowVisible(h):
                try:
                    ck,cp,cb=_proc(h)
                    if ck=='calc':found.append((h,ck,cp,cb))
                except Exception:pass
            return True
        wg.EnumChildWindows(hwnd,child,None)
        if len(found)!=1:raise Problem('target')
        hwnd,kind,pid,born=found[0]
    if kind not in ('calc','edge','chrome','notepad'):raise Problem('target')
    return Target(kind,hwnd,pid,born,container,kind)

def verify(target):
    if not isinstance(target,Target) or _window(target.container)!=target:raise Problem('stale')

def windows():
    # Only on an explicit local Refresh. We do not request titles or child text.
    if os.name!='nt':return []
    import win32gui as wg
    out=[]
    def enum(h,arg):
        if len(out)>=24:return True
        try:
            if wg.GetClassName(h) not in ('ApplicationFrameWindow','Windows.UI.Core.CoreWindow','Chrome_WidgetWin_1','Notepad','WinUIDesktopWin32WindowClass'):return True
            t=_window(h)
            if all(t.hwnd!=q.hwnd for q in out):out.append(t)
        except Exception:pass
        return True
    wg.EnumWindows(enum,None)
    return out

# IUIAutomationClient.h. Microsoft SDK vtable positions validated against the
# computer's UIAutomationCore type library by a test. Work stays on a worker MTA.
P=C.c_void_p
I=C.c_int
REF=C.byref
def guid(s):return (C.c_ubyte*16).from_buffer_copy(uuid.UUID(s).bytes_le)
def _fn(obj,slot,result,*args):
    if not obj:raise Problem('uia')
    addr=C.cast(obj,C.POINTER(C.POINTER(P)))[0][slot]
    return C.WINFUNCTYPE(result,P,*args)(addr)
def _release(ptr):
    if ptr:_fn(ptr,2,C.c_ulong)(ptr)
def _call(obj,slot,types,*args):
    hr=_fn(obj,slot,C.c_long,*types)(obj,*args)
    if hr<0:raise Problem('uia')
def _ptr(obj,slot,types=(),*args):
    out=P()
    _call(obj,slot,(*types,C.POINTER(P)),*args,REF(out))
    return out
def _integer(obj,slot):
    out=I()
    _call(obj,slot,(C.POINTER(I),),REF(out))
    return out.value
def _str(obj,slot):
    b=_ptr(obj,slot)
    if not b:return ''
    ole=C.WinDLL('oleaut32')
    try:
        size=ole.SysStringLen(b)
        if size<0 or size>160:return ''
        return C.wstring_at(b,size)
    finally:ole.SysFreeString(b)
def _rect(obj):
    rc=W.RECT()
    _call(obj,43,(C.POINTER(W.RECT),),REF(rc))
    return (rc.left,rc.top,rc.right,rc.bottom)
@contextmanager
def _access(hwnd):
    ole=C.WinDLL('ole32')
    if ole.CoInitializeEx(None,0)<0:raise Problem('uia')
    api=P();root=walker=None
    try:
        if ole.CoCreateInstance(REF(guid('ff48dba4-60ef-4201-aa87-54103eef594e')),None,1,
                                REF(guid('30cbe57d-d9d0-452a-ab13-7ac5ac4825ee')),REF(api))<0:raise Problem('uia')
        root=_ptr(api,6,(W.HWND,),W.HWND(hwnd))
        walker=_ptr(api,14)
        yield walker,root
    finally:
        _release(walker);_release(root);_release(api)
        ole.CoUninitialize()

# Browser toolbar is restricted to a user-confirmed New Tab; Notepad is point-only. Do not traverse documents, text controls,
# tab items, menus, password fields or lists containing private content.
SKIP={50004,50007,50008,50010,50011,50019,50020,50024,50025,50028,50029,50030,50035,50036}
RECOGNIZABLE={
    'chrome':('reload','refresh','forward','back','new tab','bookmarks','оновити','назад','вперед','нова вкладка','закладки','перезавантажити'),
    'edge':('reload','refresh','forward','back','new tab','favorites','оновити','назад','вперед','нова вкладка','уподобання','перезавантажити'),
    'notepad':('settings','file','edit','view','new tab','format','вигляд','файл','змінити','редагувати','нова вкладка','налаштування','параметри'),
}
SYMBOL={v:k for k,v in CALC.items()}

def _scan(target,stop,wanted=None,*,tab=False):
    import win32gui as wg
    guard=Cancel(stop)
    guard.check()
    try:verify(target)
    except Exception:raise Problem('stale') from None
    if tab:
        if not (wanted and wanted.native_tab and target.kind in ('chrome','edge') and wanted.key in ('new tab','нова вкладка')):raise Problem('unsupported')
    elif wanted is not None and (target.kind!='calc' or wanted.key not in SYMBOL):raise Problem('unsupported')
    left,top,right,bottom=wg.GetWindowRect(target.container)
    out=[]; count=0; matched=[]
    def walk(walker,node,depth,branch=()):
        nonlocal count
        if depth>13 or count>=260 or len(out)>=60:return
        child=_ptr(walker,4,(P,),node)
        serial=0
        while child:
            serial+=1
            nxt=None
            try:
                guard.check()
                count+=1
                pid=_integer(child,20)
                role=_integer(child,21)
                if (pid==target.pid and (role not in SKIP or (target.kind=='calc' and role==50025)) and not _integer(child,35) and not _integer(child,38)):
                    if role in (50000,50031) and _integer(child,28):
                        if target.kind=='calc':
                            key=_str(child,29)
                            label=SYMBOL.get(key)
                        else:
                            raw=_str(child,23).strip().casefold()
                            label=next((a for a in RECOGNIZABLE[target.kind] if raw==a or raw.startswith((a+' (',a+' [',a+', '))),None)
                            key=label
                        if label:
                            r=_rect(child)
                            if (left<=r[0]<r[2]<=right and top<=r[1]<r[3]<=bottom and
                                    r[2]-r[0]<500 and r[3]-r[1]<300):
                                # Only a tab-strip button at the top of a supported browser.
                                # No descendants of document, list, text or input controls.
                                native_tab=bool(target.kind in ('chrome','edge') and role==50000
                                       and key in ('new tab','нова вкладка') and 0<=r[1]-top<=110
                                       and r[3]-r[1]<=86 and any(roleid in (50018,50021) for roleid,_ in branch))
                                ref=Ref(key,label,r,branch,native_tab);out.append(ref)
                                if wanted and ref==wanted:
                                    _fn(child,1,C.c_ulong)(child);matched.append(child)
                    else:walk(walker,child,depth+1,branch+((role,serial),))
                if count<260 and len(out)<60:nxt=_ptr(walker,6,(P,),child)
            finally:
                _release(child)
            child=nxt
    with _access(target.hwnd) as (walker,node):
        try:
            walk(walker,node,0)
            guard.check()
            if wanted is not None:
                if len(matched)!=1 or sum(x.key==wanted.key for x in out)!=1:raise Problem('stale')
                verify(target)
                ptr=matched[0]
                if tab:
                    title=_str(ptr,23).casefold().strip()
                    if (not wanted.native_tab or _integer(ptr,21)!=50000
                        or not (title==wanted.key or title.startswith((wanted.key+' (',wanted.key+' [')))):raise Problem('stale')
                elif _str(ptr,29)!=wanted.key:raise Problem('stale')
                if (_integer(ptr,20)!=target.pid or _integer(ptr,35)
                    or _integer(ptr,38) or not _integer(ptr,28) or _rect(ptr)!=wanted.rect):raise Problem('stale')
                pattern=_ptr(ptr,16,(I,),10000)
                try:
                    invoke=_ptr(pattern,0,(P,),REF(guid('fb377fbe-8ea6-46d5-9c73-6499642d3059')))
                    try:
                        guard.check();_call(invoke,3,())
                    finally:_release(invoke)
                finally:_release(pattern)
        finally:
            for ptr in matched:_release(ptr)
    return tuple(out)

def inspect(target,stop):
    return _scan(target,stop)

def invoke_one(target,ref,stop):
    if not isinstance(ref,Ref) or ref.key not in SYMBOL or target.kind!='calc':raise Problem('unsupported')
    return _scan(target,stop,ref)

def preview(target,stop):
    """Memory-only preview of selected Calculator or Notepad, never a browser or desktop."""
    if target.kind not in ('calc','notepad'):raise Problem('unsupported')
    import struct,win32gui as wg
    verify(target)
    if stop.is_set():raise Problem('cancel')
    hwnd=target.hwnd
    x,y,w,h=wg.GetClientRect(hwnd)
    if w<40 or h<40 or w>4096 or h>4096 or w*h>7_000_000:raise Problem('unsupported')
    # Top-down DIB: no screen DC, no raw display copy, no dependency on MFC.
    gdi=C.WinDLL('gdi32',use_last_error=True)
    gdi.CreateCompatibleDC.restype=P;gdi.CreateDIBSection.restype=P;gdi.SelectObject.restype=P
    dc=P(gdi.CreateCompatibleDC(None))
    if not dc:raise Problem('capture')
    bit=old=None;pixels=P()
    try:
        info=C.create_string_buffer(struct.pack('<IiiHHIIiiII',40,w,-h,1,32,0,w*h*4,0,0,0,0))
        bit=P(gdi.CreateDIBSection(dc,info,0,REF(pixels),None,0))
        if not bit or not pixels:raise Problem('capture')
        old=P(gdi.SelectObject(dc,bit))
        if not old or old.value==P(-1).value:raise Problem('capture')
        # Client-only flags; a compositor can return success with an empty
        # frame. Recheck identity and dimensions before a single classic retry.
        for flags in (3,1):
            verify(target)
            if stop.is_set():raise Problem('cancel')
            if wg.GetClientRect(hwnd)!=(x,y,w,h):raise Problem('stale')
            C.memset(pixels,0,w*h*4)
            if not C.windll.user32.PrintWindow(W.HWND(hwnd),dc,flags):continue
            if not gdi.GdiFlush() or stop.is_set():raise Problem('capture')
            verify(target)
            raw=C.string_at(pixels,w*h*4)
            stride=4*max(1,(w*h)//160000)
            if any(len(set(raw[k::stride]))>=2 for k in range(3)):return w,h,raw
        raise Problem('capture')
    finally:
        if old and old.value!=P(-1).value:gdi.SelectObject(dc,old)
        gdi.DeleteDC(dc)
        if bit:gdi.DeleteObject(bit)


def invoke_tab(target,ref,stop):
    if not isinstance(ref,Ref) or not ref.native_tab or target.kind not in ('chrome','edge'):
        raise Problem('unsupported')
    return _scan(target,stop,ref,tab=True)

@dataclass(frozen=True)
class Placement:
    target: Target
    before: tuple
    after: tuple
    workspace: tuple

def current_area(target):
    import win32api,win32gui,win32con
    verify(target)
    if C.windll.user32.IsZoomed(W.HWND(target.container)) or not win32gui.GetWindowLong(target.container,win32con.GWL_STYLE)&win32con.WS_THICKFRAME:
        raise Problem('normal')
    bounds=tuple(win32gui.GetWindowRect(target.container))
    area=tuple(win32api.GetMonitorInfo(win32api.MonitorFromWindow(target.container,win32con.MONITOR_DEFAULTTONEAREST))['Work'])
    x,y,r,b=bounds;left,top,right,bottom=area
    if not (x<r and y<b and x>=left-24 and y>=top-24 and r<=right+24 and b<=bottom+24):raise Problem('normal')
    return bounds,area

def plan_placement(target,direction):
    before,work=current_area(target)
    left,top,right,bottom=work
    if right-left<720 or bottom-top<350:raise Problem('normal')
    mid=(left+right)//2
    if direction=='left':bounds=(left,top,mid,bottom)
    elif direction=='right':bounds=(mid,top,right,bottom)
    elif direction=='center':
        w=round(.72*(right-left));h=round(.8*(bottom-top))
        l=mid-w//2;t=(top+bottom-h)//2;bounds=(l,t,l+w,t+h)
    else:raise Problem('unsupported')
    return Placement(target,before,bounds,work)

def apply_placement(plan,stop):
    # A prior preview is invalid as soon as geometry, monitor or identity changes.
    from .upstream import moved
    import win32gui,win32con
    actual,work=current_area(plan.target)
    if stop.is_set():raise Problem('cancel')
    if (moved(plan.before,actual) or actual!=plan.before or work!=plan.workspace
        or plan.target.kind not in ('calc','notepad','chrome','edge')):raise Problem('stale')
    x,y,r,b=plan.after
    if not (work[0]-24<=x<r<=work[2]+24 and work[1]-24<=y<b<=work[3]+24):raise Problem('stale')
    verify(plan.target)
    if stop.is_set():raise Problem('cancel')
    win32gui.SetWindowPos(plan.target.container,0,x,y,r-x,b-y,win32con.SWP_NOZORDER|win32con.SWP_NOACTIVATE|win32con.SWP_NOOWNERZORDER)
    actual,after=current_area(plan.target)
    if after!=work or actual==plan.before and actual!=plan.after:raise Problem('stale')
    return Placement(plan.target,actual,plan.before,work)
