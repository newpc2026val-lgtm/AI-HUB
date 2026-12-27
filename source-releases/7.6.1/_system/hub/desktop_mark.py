"""Synchronize only the owner's canonical AI Sync Hub desktop link.

Windows IShellLinkW / IPersistFile are used in-process; no scripts, elevation,
working-directory changes or global icon-cache resets.
"""
import ctypes as c
from pathlib import Path
from uuid import UUID, uuid4
import os
import stat
import threading

PRODUCT="AI Sync Hub Rebuilt"
_ICONS={"orbit":"hub/icon.ico","slate":"ui/icon-slate.ico",
        "tide":"ui/icon-tide.ico","paper":"ui/icon-paper.ico"}


def _regular(p):
    try:
        st=p.lstat()
        return (stat.S_ISREG(st.st_mode) and st.st_nlink==1
                and not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and p.resolve(strict=True)==p)
    except OSError:
        return False


def _method(obj,index,*args,result=c.c_long):
    vtable=c.cast(obj,c.POINTER(c.POINTER(c.c_void_p))).contents
    return c.WINFUNCTYPE(result,c.c_void_p,*args)(vtable[index])


def _ok(hr):
    if hr<0:
        raise OSError("Windows shell rejected the link update")


def _read_link(ole,filename,save=None):
    ptr=c.c_void_p
    string=c.c_wchar_p
    link,storage=ptr(),ptr()
    def iid(s):
        return (c.c_ubyte*16).from_buffer_copy(UUID(s).bytes_le)
    _ok(ole.CoCreateInstance(iid("00021401-0000-0000-c000-000000000046"),None,1,
                            iid("000214f9-0000-0000-c000-000000000046"),c.byref(link)))
    try:
        query=_method(link,0,ptr,c.POINTER(ptr))
        _ok(query(link,iid("0000010b-0000-0000-c000-000000000046"),c.byref(storage)))
        _ok(_method(storage,5,string,c.c_ulong)(storage,str(filename),0))
        def field(index,*tail):
            buf=c.create_unicode_buffer(32768)
            _ok(_method(link,index,string,c.c_int,*(t for t,_ in tail))(
                 link,buf,len(buf),*(v for _,v in tail)))
            return buf.value
        image_index=c.c_int()
        fields=(field(3,(ptr,None),(c.c_ulong,4)),field(8),field(10),field(6),
                field(16,(c.POINTER(c.c_int),c.byref(image_index))),image_index.value)
        if save:
            destination,ico=save
            _ok(_method(link,17,string,c.c_int)(link,str(ico),0))
            _ok(_method(storage,6,string,c.c_int)(storage,str(destination),0))
        return fields
    finally:
        for p in (storage,link):
            if p:
                _method(p,2,result=c.c_ulong)(p)


def _update(root,variant):
    if os.name!="nt" or variant not in _ICONS or root.name!=PRODUCT:
        return False
    if root.parent.name.casefold()!="desktop" or root.resolve()!=root:
        return False
    exe=root/(PRODUCT+".exe")
    link=root.parent/(PRODUCT+".lnk")
    ico=root/"_system"/_ICONS[variant]
    if not all(_regular(p) for p in (link,exe,ico)):
        return False
    if link.stat().st_size>1024*1024:
        return False
    previous=link.read_bytes()
    temp=root.parent/("."+PRODUCT+"."+uuid4().hex+".lnk")
    ole=c.WinDLL("ole32.dll",winmode=0x800)
    _ok(ole.CoInitializeEx(None,2))
    try:
        state=_read_link(ole,link)
        target=Path(state[0])
        if not target.is_absolute() or target!=exe:
            return False
        if Path(state[4])!=ico or state[5]:
            if temp.exists() or _read_link(ole,link,(temp,ico))!=state or not _regular(temp):
                return False
            updated=_read_link(ole,temp)
            if (updated[:4]!=state[:4] or Path(updated[4])!=ico or updated[5]!=0
                    or not _regular(link) or previous!=link.read_bytes()):
                return False
            os.replace(temp,link)
        notify=c.WinDLL("shell32.dll",winmode=0x800).SHChangeNotify
        notify.argtypes=(c.c_long,c.c_uint,c.c_wchar_p,c.c_void_p)
        notify.restype=None
        notify(0x2000,0x0005|0x2000,str(link),None)  # UPDATEITEM, PATHW, FLUSHNOWAIT
        return True
    finally:
        if _regular(temp):
            temp.unlink(missing_ok=True)
        ole.CoUninitialize()


_lock=threading.Lock()
_pending=None
_running=False


def schedule(variant):
    """Serialize rapid choices; last choice wins even during Explorer refresh."""
    global _pending,_running
    if os.name!="nt" or variant not in _ICONS:
        return
    root=Path(__file__).resolve().parents[2]
    if root!=Path.home()/"Desktop"/PRODUCT:
        return
    def worker():
        global _pending,_running
        while True:
            with _lock:
                if _pending is None:
                    _running=False
                    return
                item,_pending=_pending,None
            try:
                _update(root,item)
            except (AttributeError,ValueError,OSError):
                pass  # Do not block Qt if the Explorer link is locked or missing.
    with _lock:
        _pending=variant
        if not _running:
            _running=True
            threading.Thread(target=worker,name="HubIcon",daemon=True).start()
