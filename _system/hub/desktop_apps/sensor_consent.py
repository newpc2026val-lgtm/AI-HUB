"""Fixed-path native-only, foreground UAC handoff for the reviewed local sensor helper.

No downloads, elevation of Hub, external commands, registry writes, retry timer, service
changes, or Qt/JS bridge. Standard Windows consent is always the final authority.
"""
from __future__ import annotations
import ctypes as ct
from ctypes import wintypes as wt
from contextlib import ExitStack
from pathlib import Path
import hashlib, os, sys, stat, threading
from dataclasses import dataclass
from .cpu_telemetry import HELPER_SHA, HELPER_BYTES

LIB_PATH=Path(r"C:\Program Files\AI Sync Hub Sensors\HubCpuSensors.exe")
DRIVER_FILE=r"System32\DriverStore\FileRepository\pawnio.inf_amd64_a72a2f969b8b7496\PawnIO.sys"
DRIVER_PATH=Path("C:\\Windows\\"+DRIVER_FILE)
DRIVER_SHA="fca6e7d58b0cf38dbb913a2b9e532f48629145d395f454b16a9f58e97b8d3940"
POWER={"S-1-5-18","S-1-5-32-544","S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"}
P=ct.c_void_p
REF=ct.POINTER(P)
ACCESS_MODIFY=0x500D0156
ROOT_MODIFY=0x500D0140

def _dll(name):
    return ct.WinDLL(name+".dll",use_last_error=True,winmode=0x800)

def _fn(dll,name,result,args):
    f=getattr(dll,name);f.restype=result;f.argtypes=args
    return f

def foreground(hwnd):
    """Visible Hub HWND, this unelevated process, interactive local console only."""
    if os.name!="nt" or not hwnd:return False
    try:
        user,wts,shell=_dll("user32"),_dll("wtsapi32"),_dll("shell32")
        get=_fn(user,"GetForegroundWindow",wt.HWND,())
        vis=_fn(user,"IsWindowVisible",wt.BOOL,(wt.HWND,))
        owner=_fn(user,"GetWindowThreadProcessId",wt.DWORD,(wt.HWND,ct.POINTER(wt.DWORD)))
        pid=wt.DWORD()
        if get()!=hwnd or not vis(hwnd) or not owner(hwnd,ct.byref(pid)) or pid.value!=os.getpid():
            return False
        if _fn(shell,"IsUserAnAdmin",wt.BOOL,())():
            return False
        buf,n=P(),wt.DWORD()
        query=_fn(wts,"WTSQuerySessionInformationW",wt.BOOL,(wt.HANDLE,wt.DWORD,ct.c_int,REF,ct.POINTER(wt.DWORD)))
        free=_fn(wts,"WTSFreeMemory",None,(P,))
        if not query(None,0xffffffff,16,ct.byref(buf),ct.byref(n)):
            return False
        try:
            return n.value>=2 and buf.value and ct.c_ushort.from_address(buf.value).value==0
        finally:
            if buf.value:free(buf)
    except (OSError,AttributeError,ValueError):
        return False

def input_from_os(device):
    """Reject synthetic Qt/QTest events before calling, and untrusted Windows messages here.

    IMO_HARDWARE can include trusted UIAccess software. This isn't an authentication
    primitive; it gates only a clearly labeled native button, never a WebEngine route.
    """
    if os.name!="nt" or device not in (1,2):return False
    class Source(ct.Structure):
        _fields_=[("device",ct.c_int),("origin",ct.c_int)]
    state=Source()
    try:
        u=_dll("user32")
        return bool(_fn(u,"GetCurrentInputMessageSource",wt.BOOL,(ct.POINTER(Source),))(ct.byref(state))
                    and state.device==device and state.origin==1)
    except (OSError, AttributeError):
        return False

def simple_acl(owner, entries, root=False):
    """Refuse unknown ACE types, unprivileged writers or a user-owned binary/directory."""
    if owner not in POWER or not 1<=len(entries)<=96:return False
    mask=ROOT_MODIFY if root else ACCESS_MODIFY
    for ace,flags,sid,access in entries:
        if ace not in (0,1) or not sid:return False
        if not ace and not flags&8 and access&mask and sid not in POWER:return False
    return True

def _security(handle,kernel,adv,root=False):
    o,d,sd,ace=P(),P(),P(),P()
    sec=_fn(adv,"GetSecurityInfo",wt.DWORD,(wt.HANDLE,ct.c_int,wt.DWORD,REF,REF,REF,REF,REF))
    free=_fn(kernel,"LocalFree",P,(P,))
    if sec(handle,1,5,ct.byref(o),None,ct.byref(d),None,ct.byref(sd)):return False
    sid_string=_fn(adv,"ConvertSidToStringSidW",wt.BOOL,(P,REF))
    get_ace=_fn(adv,"GetAce",wt.BOOL,(P,wt.DWORD,REF))
    def text(sid):
        result=P()
        if not sid or not sid_string(sid,ct.byref(result)):return ""
        try:return ct.wstring_at(result)
        finally:free(result)
    try:
        if not(d.value and o.value and sd.value):return False
        total=ct.c_ushort.from_address(d.value+4).value
        if total>96:return False
        entries=[]
        for idx in range(total):
            if not get_ace(d,idx,ct.byref(ace)) or not ace.value:return False
            h=ct.c_ubyte.from_address(ace.value).value
            flags=ct.c_ubyte.from_address(ace.value+1).value
            size=ct.c_ushort.from_address(ace.value+2).value
            if h not in (0,1) or size<16:return False
            access=ct.c_uint32.from_address(ace.value+4).value
            entries.append((h,flags,text(ace.value+8),access))
        return simple_acl(text(o.value),entries,root)
    finally:
        if sd.value:free(sd)

def _open(path,keeper,*,directory=False,protected=False,drive=False):
    """Pin path and ACL with an open non-following handle until consent returns."""
    k,a=_dll("kernel32"),_dll("advapi32")
    fn=_fn(k,"CreateFileW",wt.HANDLE,(wt.LPCWSTR,wt.DWORD,wt.DWORD,P,wt.DWORD,wt.DWORD,wt.HANDLE))
    close=_fn(k,"CloseHandle",wt.BOOL,(wt.HANDLE,))
    access=0x20000 | (0x80000000 if not directory else 0)
    attrs=0x00200000 | (0x02000000 if directory else 0) # open the reparse itself, backup semantics for directory
    share=7 if drive else 1
    invalid=P(-1).value
    h=fn(str(path),access,share,None,3,attrs,None)
    if h in (None,invalid):raise OSError("Protected input unavailable")
    keeper.callback(close,h)
    real=_fn(k,"GetFinalPathNameByHandleW",wt.DWORD,(wt.HANDLE,wt.LPWSTR,wt.DWORD,wt.DWORD))
    buf=ct.create_unicode_buffer(1024)
    n=real(h,buf,len(buf),0)
    s=path.lstat()
    if not 0<n<len(buf) or buf.value.casefold()!=(r"\\?"+"\\"+str(path)).casefold():
        raise OSError("Path identity mismatch")
    if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or directory!=stat.S_ISDIR(s.st_mode):
        raise OSError("Non-ordinary input")
    if not directory and (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1):
        raise OSError("Linked or unusual binary")
    if protected and not _security(h,k,a,drive):raise PermissionError("Unreviewed ACL")
    return h

def _installed_driver_metadata():
    """Return documented, read-only SCM registry settings, never open the device."""
    import winreg
    try:
        key=winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"SYSTEM\CurrentControlSet\Services\PawnIO",0,winreg.KEY_QUERY_VALUE)
    except FileNotFoundError:
        return "missing",None
    with key:
        values={k:winreg.QueryValueEx(key,k) for k in ("ImagePath","Type","Start")}
    configured,kind=values["ImagePath"]
    if kind not in (winreg.REG_SZ,winreg.REG_EXPAND_SZ) or not isinstance(configured,str) or configured.casefold()!=("\\SystemRoot\\"+DRIVER_FILE).casefold():
        return "unverified",None
    start,kind=values["Start"]
    if values["Type"]!=(1,winreg.REG_DWORD) or kind!=winreg.REG_DWORD or start not in range(5):
        return "unverified",None
    return "known",start

def _driver_service():
    """The SCM checks running state; no handle with START or modify access."""
    a=_dll("advapi32")
    manager=_fn(a,"OpenSCManagerW",wt.HANDLE,(wt.LPCWSTR,wt.LPCWSTR,wt.DWORD))
    service=_fn(a,"OpenServiceW",wt.HANDLE,(wt.HANDLE,wt.LPCWSTR,wt.DWORD))
    close=_fn(a,"CloseServiceHandle",wt.BOOL,(wt.HANDLE,))
    status=_fn(a,"QueryServiceStatus",wt.BOOL,(wt.HANDLE,ct.POINTER(wt.DWORD)))
    with ExitStack() as handles:
        m=manager(None,None,1) # SC_MANAGER_CONNECT
        if not m:return "unavailable"
        handles.callback(close,m)
        child=service(m,"PawnIO",4) # SERVICE_QUERY_STATUS
        if not child:return "missing" if ct.get_last_error()==1060 else "unavailable"
        handles.callback(close,child)
        data=(wt.DWORD*7)()
        if not status(child,data):return "unavailable"
        if data[0]!=1:return "unverified" # SERVICE_KERNEL_DRIVER
        return {1:"stopped",2:"transition",3:"transition",4:"running",
                5:"transition",6:"transition"}.get(data[1],"unavailable")

def _driver_binary_known(keeper):
    """Pin the existing, protected official installed driver for this process."""
    if any(p.lstat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT for p in (DRIVER_PATH,*DRIVER_PATH.parents)):
        return False
    _open(DRIVER_PATH,keeper)
    with DRIVER_PATH.open("rb") as file:
        return hashlib.file_digest(file,"sha256").hexdigest()==DRIVER_SHA

def _classify_driver(keeper,*,metadata=_installed_driver_metadata,service=_driver_service,
                     known_binary=_driver_binary_known,path=DRIVER_PATH):
    """Separate stopped/broken/denied from absent. Only exact running authorizes sensors."""
    try:
        status,start=metadata()
        if status=="missing":
            running=service()
            if running!="missing":return "unavailable" if running=="unavailable" else "unverified"
            # An orphaned, possibly untrusted driver must not be described as a
            # clean installation. Do not recommend automatically overwriting it.
            try:path.lstat()
            except FileNotFoundError:return "absent"
            return "unverified"
        if status!="known":return "unverified"
        try:valid=known_binary(keeper)
        except (FileNotFoundError,PermissionError):return "unverified"
        if not valid:return "unverified"
        if start==4:return "disabled"
        runtime=service()
        return runtime if runtime in ("running","stopped","transition","unavailable") else "unverified"
    except (OSError,AttributeError,ValueError,TypeError,RuntimeError):
        return "unavailable"

def driver_readiness():
    """Public read-only detection for local UI; no installation or events."""
    if os.name!="nt":return "unavailable"
    with ExitStack() as held:
        return _classify_driver(held)

def _current_driver(keeper):
    # Remains the strict privileged-helper guard; all other states deny it.
    return _classify_driver(keeper)=="running"

def _driver_ready_or_absent(keeper):
    # A running reviewed driver is used as-is. A clean absent driver is installed
    # silently by the elevated helper; disabled or unverified drivers stay untouched.
    return _classify_driver(keeper) in ("running","absent")

def _helper_running():
    """Treat a known process name as busy; false positives merely suppress a prompt."""
    k=_dll("kernel32")
    class Entry(ct.Structure):
        _fields_=[("size",wt.DWORD),("usage",wt.DWORD),("pid",wt.DWORD),("heap",ct.c_size_t),
                  ("module",wt.DWORD),("threads",wt.DWORD),("parent",wt.DWORD),("priority",wt.LONG),
                  ("flags",wt.DWORD),("exe",wt.WCHAR*260)]
    snap=_fn(k,"CreateToolhelp32Snapshot",wt.HANDLE,(wt.DWORD,wt.DWORD))(2,0)
    close=_fn(k,"CloseHandle",wt.BOOL,(wt.HANDLE,))
    if snap in (None,P(-1).value):return True
    first=_fn(k,"Process32FirstW",wt.BOOL,(wt.HANDLE,ct.POINTER(Entry)))
    step=_fn(k,"Process32NextW",wt.BOOL,(wt.HANDLE,ct.POINTER(Entry)))
    e=Entry();e.size=ct.sizeof(e)
    try:
        if not first(snap,ct.byref(e)):return True
        while True:
            if e.exe.casefold()==LIB_PATH.name.casefold():return True
            if not step(snap,ct.byref(e)):return ct.get_last_error()!=18 # ERROR_NO_MORE_FILES
    finally:close(snap)

def _installed_payload(keeper):
    f=LIB_PATH
    _open(Path(f.anchor),keeper,directory=True,protected=True,drive=True)
    _open(f.parent.parent,keeper,directory=True,protected=True)
    _open(f.parent,keeper,directory=True,protected=True)
    _open(f,keeper,protected=True)
    if not all(item==f for item in f.parent.iterdir()) or f.stat().st_size!=HELPER_BYTES:return False
    with f.open("rb") as half:
        return hashlib.file_digest(half,"sha256").hexdigest()==HELPER_SHA

def _payload(keeper):
    """Only hold the reviewed executable and protected parent directories."""
    try:
        return _installed_payload(keeper)
    except (OSError,ValueError,AttributeError,RuntimeError):
        return False

def consent_policy():
    """Read policy only; never run if Windows is configured to elevate without real consent."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
            0,winreg.KEY_QUERY_VALUE | winreg.KEY_WOW64_64KEY) as key:
        profile={k:winreg.QueryValueEx(key,k) for k in
                 ("EnableLUA","ConsentPromptBehaviorAdmin","ConsentPromptBehaviorUser","PromptOnSecureDesktop")}
    return (profile["EnableLUA"]==(1,winreg.REG_DWORD) and
            profile["PromptOnSecureDesktop"]==(1,winreg.REG_DWORD) and
            profile["ConsentPromptBehaviorAdmin"] in tuple((v,winreg.REG_DWORD) for v in (1,2,3,4,5)) and
            profile["ConsentPromptBehaviorUser"] in tuple((v,winreg.REG_DWORD) for v in (1,3)))

class Child:
    """Own the broker's handle. Synchronize/query only; no terminate or read memory."""
    def __init__(self,kernel,handle):
        self.kernel,self.handle,self.lock=kernel,handle,threading.Lock()
        self.pid=_fn(kernel,"GetProcessId",wt.DWORD,(wt.HANDLE,))(handle) or None

    def alive(self):
        with self.lock:
            if not self.handle:return False
            wait=_fn(self.kernel,"WaitForSingleObject",wt.DWORD,(wt.HANDLE,wt.DWORD))
            # Fail closed for prompt gating if the broker gives an unusual handle.
            return wait(self.handle,0)!=0

    def close(self):
        with self.lock:
            if self.handle:
                _fn(self.kernel,"CloseHandle",wt.BOOL,(wt.HANDLE,))(self.handle)
                self.handle=None

@dataclass(frozen=True)
class Offer:
    state: str
    child: Child | None=None

def _runas(hwnd):
    # Standard Windows UAC. No args and no inherited user-controlled working folder.
    class ExecInfo(ct.Structure):
        _fields_=[("cbSize",wt.DWORD),("fMask",wt.ULONG),("hwnd",wt.HWND),("lpVerb",wt.LPCWSTR),
                  ("lpFile",wt.LPCWSTR),("lpParameters",wt.LPCWSTR),("lpDirectory",wt.LPCWSTR),
                  ("nShow",ct.c_int),("hInstApp",wt.HINSTANCE),("lpIDList",P),("lpClass",wt.LPCWSTR),
                  ("hkeyClass",wt.HANDLE),("dwHotKey",wt.DWORD),("icon",wt.HANDLE),("hProcess",wt.HANDLE)]
    u,s,k=_dll("ole32"),_dll("shell32"),_dll("kernel32")
    init=_fn(u,"CoInitializeEx",ct.c_long,(P,wt.DWORD))
    uninit=_fn(u,"CoUninitialize",None,())
    if init(None,6)<0:return "failed"
    try:
        # offer() holds verified Program Files handles through the broker call.
        # A copy embedded in the Hub package is not an elevation target.
        target=LIB_PATH
        info=ExecInfo(); info.cbSize=ct.sizeof(info); info.fMask=0x140; info.hwnd=hwnd
        info.lpVerb="runas"; info.lpFile=str(target); info.lpParameters=None
        info.lpDirectory=str(target.parent); info.nShow=0
        sys.audit("hub.sensors.interactive_uac")
        yes=_fn(s,"ShellExecuteExW",wt.BOOL,(ct.POINTER(ExecInfo),))(ct.byref(info))
        error=ct.get_last_error()
        child=None
        if info.hProcess:
            if yes:child=Child(k,info.hProcess)
            else:_fn(k,"CloseHandle",wt.BOOL,(wt.HANDLE,))(info.hProcess)
        return Offer("opened",child) if yes else "cancelled" if error==1223 else "blocked"
    finally:uninit()

def offer(hwnd,cpu,*,_foreground=foreground,_valid=lambda:True,_known_payload=_payload,_known_driver=_driver_ready_or_absent,
          _busy=_helper_running,_execute=_runas,_policy=consent_policy,_clock=None):
    """Called once by the native control. Injection parameters exist only for isolated unit tests."""
    from time import time
    from .cpu_telemetry import decode_state,trusted_reader_source
    try:
        if not (_valid() and _foreground(hwnd)):return "inactive"
        if not _policy():return "blocked"
        when=_clock or time
        if _busy() or decode_state(trusted_reader_source(),cpu,int(when()*1000)):return "busy"
        with ExitStack() as held:
            if not _known_payload(held):return "review"
            if not _known_driver(held):return "driver"
            if _busy():return "busy"
            if not (_valid() and _foreground(hwnd)):return "inactive"
            if not _policy():return "blocked"
            return _execute(hwnd)
    except (OSError,ValueError,AttributeError,RuntimeError):
        return "blocked"
