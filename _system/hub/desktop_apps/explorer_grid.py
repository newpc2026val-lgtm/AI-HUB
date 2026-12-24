"""Read-only Explorer desktop grid. Never requests item names or modifies the shell.

IShellWindows::FindWindowSW(SWC_DESKTOP) → IServiceProvider top-level browser
→ IShellBrowser::QueryActiveShellView → IFolderView::GetSpacing/GetItemPosition.
Anonymous points stay in this process; if Explorer cannot prove a stable grid,
callers use Windows icon metrics and their normal monitor work area.
"""
from __future__ import annotations
import ctypes as c
from ctypes import wintypes as w
from collections import Counter
import os
import threading
import time
import uuid

P=c.c_void_p
H=c.c_long
CALL=getattr(c,"WINFUNCTYPE",c.CFUNCTYPE)
_cache=(None,0.0)
_running=False
_mutex=threading.Lock()

class GUID(c.Structure):
    _fields_=[("data",c.c_ubyte*16)]

class VARIANT(c.Structure):
    _fields_=[("type",w.WORD),("r1",w.WORD),("r2",w.WORD),("r3",w.WORD),("arg0",P),("arg1",P)]

def guid(s):
    return GUID.from_buffer_copy(uuid.UUID(s).bytes_le)

def call(pointer,index,*args):
    table=c.cast(pointer,c.POINTER(c.POINTER(P)))[0]
    return CALL(args[0],P,*args[1:])(table[index])

def desktop_geometry():
    """Actual desktop view pitch and physical item origins, with no filenames."""
    if os.name!="nt":return None
    handles=[]
    try:
        ole=c.WinDLL("ole32.dll",winmode=0x800)
        user=c.WinDLL("user32.dll",winmode=0x800)
        ole.CoInitializeEx.argtypes=(P,w.DWORD);ole.CoInitializeEx.restype=H
        ole.CoUninitialize.argtypes=();ole.CoUninitialize.restype=None
        ole.CoTaskMemFree.argtypes=(P,);ole.CoTaskMemFree.restype=None
        if ole.CoInitializeEx(None,2)<0:return None
        try:
            def hold(pointer):
                if not pointer.value:raise OSError("No view")
                handles.append(pointer)
                return pointer
            def ensure(hr):
                if hr!=0:raise OSError("Desktop view unavailable")
            new=ole.CoCreateInstance
            G=c.POINTER(GUID);R=c.POINTER(P);V=c.POINTER(VARIANT)
            new.argtypes=(G,P,w.DWORD,G,R);new.restype=H
            shell=P()
            ensure(new(c.byref(guid("9ba05972-f6a8-11cf-a442-00a0c90a8f39")),None,1|4,
                         c.byref(guid("85cb6900-4d95-11cf-960c-0080c7f4ee85")),c.byref(shell)))
            hold(shell)
            empty=VARIANT();loc=VARIANT();loc.type=3
            win=w.LONG();disp=P()
            ensure(call(shell,15,H,V,V,c.c_int,c.POINTER(w.LONG),c.c_int,R)(
                shell,c.byref(loc),c.byref(empty),8,c.byref(win),1,c.byref(disp)))
            hold(disp)
            sp=P();browser=P();view=P();folder=P()
            def query(obj,iid,value):
                ensure(call(obj,0,H,G,R)(obj,c.byref(guid(iid)),c.byref(value)))
                return hold(value)
            query(disp,"6d5140c1-7436-11ce-8034-00aa006009fa",sp)
            ensure(call(sp,3,H,G,G,R)(sp,c.byref(guid("4c96be40-915c-11cf-99d3-00aa004ae837")),
                   c.byref(guid("000214e2-0000-0000-c000-000000000046")),c.byref(browser)))
            hold(browser)
            ensure(call(browser,15,H,R)(browser,c.byref(view)))
            hold(view)
            view_hwnd=P()
            ensure(call(view,3,H,R)(view,c.byref(view_hwnd)))
            query(view,"cde725b0-ccc9-4519-917e-325d72fab4ce",folder)
            point=c.POINTER(w.POINT)
            spacing=w.POINT()
            ensure(call(folder,12,H,point)(folder,c.byref(spacing)))
            if not 24<=spacing.x<=512 or not 24<=spacing.y<=512:return None
            item_count=c.c_int()
            ensure(call(folder,7,H,w.UINT,c.POINTER(c.c_int))(folder,2,c.byref(item_count)))
            to_screen=user.ClientToScreen;to_screen.argtypes=(w.HWND,point);to_screen.restype=w.BOOL
            output=[]
            for i in range(min(128,max(0,item_count.value))):
                pidl=P()
                if call(folder,6,H,c.c_int,R)(folder,i,c.byref(pidl)) or not pidl.value:continue
                try:
                    pt=w.POINT()
                    if (call(folder,11,H,P,point)(folder,pidl,c.byref(pt))==0
                            and to_screen(view_hwnd,c.byref(pt))):
                        output.append((pt.x,pt.y))
                finally:
                    ole.CoTaskMemFree(pidl)
            # Keep no Shell objects, names or icons. Only two spacings and anonymous coordinates.
            return (int(spacing.x),int(spacing.y)),tuple(output)
        finally:
            for obj in reversed(handles):call(obj,2,w.ULONG)(obj)
            ole.CoUninitialize()
    except (OSError,TypeError,ValueError,AttributeError):
        return None

def _refresh():
    global _cache,_running
    try:
        value=desktop_geometry()
    except Exception:
        value=None
    with _mutex:
        _cache=(value,time.monotonic())
        _running=False

def refresh(refresh_age=3):
    """Never block a Qt input frame or invoke an external command."""
    global _running
    if os.name!="nt":return
    with _mutex:
        if not _running and time.monotonic()-_cache[1]>=refresh_age:
            _running=True
            threading.Thread(target=_refresh,name="Explorer desktop grid",daemon=True).start()

def established(points,pitch):
    """Require agreement of >=2 distinct icon positions on both axes."""
    points=set(points)
    if len(points)<2:return None
    p,q=pitch
    def dist(x,y,n):return min((x-y)%n,(y-x)%n)
    scores=Counter({a:sum(dist(x,a[0],p)<=2 and dist(y,a[1],q)<=2 for x,y in points) for a in points})
    start,weight=min(scores.items(),key=lambda t:(-t[1],t[0]))
    return start if weight>=2 and weight/len(points)>=.6 else None

def physical_lattice(screen):
    """Return shell pitch, origin (physical virtual-screen pixels) and provenance.

    If no icons exist on a secondary monitor the shell does not expose a
    per-monitor item origin. Transfer measured primary work-area phase in DIPs,
    never misrepresent this as an observation on the empty monitor.
    """
    from PySide6.QtGui import QGuiApplication
    refresh()
    grid,at=_cache
    if not grid or time.monotonic()-at>25:return None
    (px,py),ordered=grid
    app=QGuiApplication.instance()
    primary=(app.primaryScreen() if app else None) or screen
    pr=max(.5,float(primary.devicePixelRatio()))
    def context(s):
        r=max(.5,float(s.devicePixelRatio()));a=s.geometry();w=s.availableGeometry()
        left,top=a.x(),a.y()
        work=(left+round((w.x()-left)*r),top+round((w.y()-top)*r))
        pts=[v for v in ordered if left<=v[0]<left+round(a.width()*r) and top<=v[1]<top+round(a.height()*r)]
        return r,work,pts
    r,work,local=context(screen)
    scaled=(max(1,round(px*r/pr)),max(1,round(py*r/pr)))
    # Prefer measured agreement across distinct points. For sparse/one-axis
    # samples the desktop's primary physical spacing is a better documented base.
    for pitch in dict.fromkeys((scaled,(px,py))):
        origin=established(local,pitch)
        if origin is not None:return pitch,origin,"observed"
    _,base,others=context(primary)
    first=established(others,(px,py))
    if first is None:return None
    offset=((first[0]-base[0])%px,(first[1]-base[1])%py)
    estimated=tuple(work[i]+round(offset[i]*r/pr) for i in (0,1))
    return scaled,estimated,"primary-phase"

def for_monitor(screen):
    lattice=physical_lattice(screen)
    if lattice is None:return None
    pitch,origin,_=lattice
    ratio=max(.5,float(screen.devicePixelRatio()));geom=screen.geometry()
    base=(geom.x(),geom.y())
    return tuple(round(a/ratio) for a in pitch),tuple(b+round((v-b)/ratio) for v,b in zip(origin,base))
