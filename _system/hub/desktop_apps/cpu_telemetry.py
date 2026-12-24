"""Strict unprivileged reader of the optional local CPU-only publisher.

No driver calls, installs, child processes, privilege changes, or network.
"""
from __future__ import annotations

import json
import math
import re
import threading
from functools import lru_cache
from dataclasses import dataclass

PROVIDER = "lhm-0.9.6/pawnio-2.2.0"
LIMIT = 4096
MAX_AGE_MS = 4200
MAX_FUTURE_MS = 500
_MODEL = re.compile(r"\bryzen(?:\(tm\))? +[3579] +[0-9]{4}[a-z0-9]{0,7}\b", re.I)
_PACKAGE = {"Core (Tdie)", "Core (Tctl)", "Core (Tctl/Tdie)"}
_CCD = re.compile(r"CCD[1-8] \(Tdie\)")
_CORE = re.compile(r"Core #([1-9]|[12][0-9]|3[0-2])")
_ALLOW = {
    "Temperature": (-20, 155),
    "Power": (0, 1100),
    "Voltage": (0.1, 2.5),
    "Clock": (1, 15000),
}

@dataclass(frozen=True)
class Frame:
    timestamp_ms: int
    rows: tuple


@dataclass(frozen=True)
class LeaseFrame:
    timestamp_ms: int
    until_ms: int
    pid: int
    token: str
    state: str
    reading: Frame | None

    def left(self, now_ms):
        return max(0,(self.until_ms-now_ms+999)//1000)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _matches(owner, model):
    if type(owner) is not str or type(model) is not str or not 3 <= len(model) <= 96 or not model.isascii() or not model.isprintable():
        return False
    a, b = _MODEL.search(owner), _MODEL.search(model)
    return bool(a and b and a.group().casefold().replace("(tm)","").split() == b.group().casefold().replace("(tm)","").split())


def _strict_packet(text,now_ms):
    if type(text) is not str or not text.isascii() or len(text)>LIMIT or type(now_ms) is not int:
        return None
    try:
        p=json.loads(text,object_pairs_hook=_unique_object)
    except (ValueError,RecursionError):
        return None
    t=p.get("t") if type(p) is dict else None
    if type(t) is not int or t<=0 or not -MAX_FUTURE_MS<=now_ms-t<=MAX_AGE_MS:
        return None
    return p if p.get("provider")==PROVIDER else None

def decode_state(text,expected_cpu,now_ms):
    """Version 2 admits a secure status heartbeat even with no temperature data."""
    packet=_strict_packet(text,now_ms)
    if packet is None or packet.keys()!={"v","provider","t","cpu","readings","pid","until","token","state"}:
        return None
    v,t,pid,until,token,state=(packet[k] for k in ("v","t","pid","until","token","state"))
    if (type(v) is not int or v!=2 or type(pid) is not int or not 1<=pid<2**32 or
        type(until) is not int or not 0<until-t<=1_800_000 or now_ms>=until or
        type(token) is not str or not re.fullmatch(r"[0-9a-f]{32}",token) or
        type(state) is not str or state not in {"preparing","installing","warming","reading","unavailable"}):
        return None
    reading=None
    if state=="reading":
        reading=_decode_rows(packet,expected_cpu)
        if reading is None:
            return None
    elif packet["cpu"]!="" or type(packet["readings"]) is not list or packet["readings"]:
        return None
    return LeaseFrame(t,until,pid,token,state,reading)

def decode_frame(text,expected_cpu,now_ms):
    """Published v2 readings, or legacy decode solely for isolated historical fixtures."""
    packet=_strict_packet(text,now_ms)
    if packet is None:
        return None
    if packet.get("v")==2:
        state=decode_state(text,expected_cpu,now_ms)
        return state.reading if state else None
    if packet.keys()!={"v","provider","t","cpu","readings"} or type(packet["v"]) is not int or packet["v"]!=1:
        return None
    return _decode_rows(packet,expected_cpu)

def _decode_rows(packet,expected_cpu):
    if not _matches(expected_cpu,packet["cpu"]):
        return None
    timestamp,readings=(packet[key] for key in ("t","readings"))
    if type(readings) is not list or not 1<=len(readings)<=64:
        return None
    exact = {
        "Power": {"Package"},
        "Voltage": {"Core (SVI2 TFN)","Core (SVI3 TFN)","CPU Core"},
        "Clock": {"Cores (Average Effective)","Cores (Average)","Bus Speed"},
    }
    rows = []
    names = set()
    for row in readings:
        if type(row) is not dict or row.keys() != {"kind","name","value"}:
            return None
        kind, name, value = (row[k] for k in ("kind","name","value"))
        if type(kind) is not str or type(name) is not str or kind not in _ALLOW or type(value) not in (int,float):
            return None
        lo,hi = _ALLOW[kind]
        if not lo <= value <= hi or not math.isfinite(value):
            return None
        if kind == "Temperature":
            if value<=1 or (name not in _PACKAGE and not _CCD.fullmatch(name) and not _CORE.fullmatch(name)):
                return None
        elif name not in exact[kind]:
            return None
        if (kind,name) in names:
            return None
        names.add((kind,name))
        rows.append(("/amdcpu/0",kind,name,value))
    if not any(kind=="Temperature" for _,kind,_,_ in rows):
        return None
    return Frame(timestamp,tuple(rows))



# The local EXE owns a session-only page file mapping. Hub never creates it,
# writes to it or elevates. Its only separate IPC action can end a verified session.
_MAP = r"Local\AISyncHub.CpuSensors.Ryzen.711"
_CAPACITY = 4112
_READ = 0x00020004  # READ_CONTROL | FILE_MAP_READ
_ADMIN = "S-1-5-32-544"
_MAX = 4096
HELPER_SHA="999e1f7dde0e53537aadda921a0e260b2a38787c7f6924bbf49f5e99434bdca2"
HELPER_BYTES=5567488
LEGACY_SHAS=frozenset({"ac60cc899a24ff4922bb9b0ca605d13e97f91520b8cef36ab21b3edc5c63cda1",
                       "ecbb19c28eeeb7abf780fe57c6852f49efe0ac6320e575ee7083c771eadc3881"})


def _read_block(raw):
    """Only committed frames with a matching trailing sequence are valid."""
    import struct
    if type(raw) is not bytes or len(raw) != _CAPACITY:
        return None
    seq, length = struct.unpack_from("<II", raw, 0)
    if not seq or seq & 1 or not 2 <= length <= _MAX or struct.unpack_from("<I", raw, 4104)[0] != seq:
        return None
    try:
        return raw[8:8 + length].decode("ascii")
    except UnicodeDecodeError:
        return None


def _policy(owner, entries, user=None):
    """Administrators owns the object; the current account is the only other ACE."""
    if owner != _ADMIN or len(entries) != 2:
        return False
    allowed = dict(entries)
    if allowed.pop(_ADMIN,None)!=0x000F000F or len(allowed)!=1:
        return False
    sid,mask=next(iter(allowed.items()))
    normal_sid=re.fullmatch(r"S-1-(?:5-21|12-1)-(?:[0-9]+-){3}[0-9]+",sid)
    return bool(normal_sid and (user is None or sid==user) and mask==_READ)

@lru_cache(maxsize=1)
def _account():
    import ctypes as ct
    from ctypes import wintypes as wt
    P=ct.c_void_p
    k=ct.WinDLL("kernel32.dll",use_last_error=True,winmode=0x800)
    a=ct.WinDLL("advapi32.dll",use_last_error=True,winmode=0x800)
    proc=k.GetCurrentProcess;proc.restype=wt.HANDLE
    tok=a.OpenProcessToken;tok.argtypes=(wt.HANDLE,wt.DWORD,ct.POINTER(P));tok.restype=wt.BOOL
    get=a.GetTokenInformation;get.argtypes=(wt.HANDLE,ct.c_int,P,wt.DWORD,ct.POINTER(wt.DWORD));get.restype=wt.BOOL
    close=k.CloseHandle;close.argtypes=(wt.HANDLE,);close.restype=wt.BOOL
    free=k.LocalFree;free.argtypes=(P,);free.restype=P
    sid=a.ConvertSidToStringSidW;sid.argtypes=(P,ct.POINTER(P));sid.restype=wt.BOOL
    handle,text,need=P(),P(),wt.DWORD()
    if not tok(proc(),8,ct.byref(handle)):
        return None
    try:
        get(handle,1,None,0,ct.byref(need))
        if not ct.sizeof(P)<=need.value<=4096:return None
        buf=ct.create_string_buffer(need.value)
        if not get(handle,1,buf,len(buf),ct.byref(need)):return None
        pointer=P.from_buffer(buf).value
        if not pointer or not sid(pointer,ct.byref(text)):return None
        try:return ct.wstring_at(text)
        finally:free(text)
    finally:close(handle)

def _protected(handle,kernel,aclapi):
    import ctypes as ct
    from ctypes import wintypes as wt
    P=ct.c_void_p
    REF=ct.POINTER(P)
    owner, dacl, descriptor, ace = P(), P(), P(), P()
    get=aclapi.GetSecurityInfo
    get.argtypes=(wt.HANDLE,ct.c_int,wt.DWORD,REF,REF,REF,REF,REF)
    get.restype=wt.DWORD
    sid_text=aclapi.ConvertSidToStringSidW
    sid_text.argtypes=(P,REF)
    sid_text.restype=wt.BOOL
    get_ace=aclapi.GetAce
    get_ace.argtypes=(P,wt.DWORD,REF)
    get_ace.restype=wt.BOOL
    free=kernel.LocalFree
    free.argtypes=(P,)
    free.restype=P
    def as_sid(sid):
        value=P()
        if not sid or not sid_text(sid,ct.byref(value)):
            return ""
        try:
            return ct.wstring_at(value)
        finally:
            free(value)
    # SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION.
    if get(handle,6,5,ct.byref(owner),None,ct.byref(dacl),None,ct.byref(descriptor)):
        return False
    try:
        if not dacl.value or not owner.value or not descriptor.value or as_sid(owner)!=_ADMIN:
            return False
        if ct.c_uint16.from_address(dacl.value+4).value!=2:
            return False
        entries=[]
        for i in range(2):
            if not get_ace(dacl,i,ct.byref(ace)) or not ace.value:
                return False
            # Only simple ACCESS_ALLOWED_ACE records; no conditional/inheritable ACEs.
            if ct.c_uint16.from_address(ace.value).value!=0:
                return False
            if ct.c_uint16.from_address(ace.value+2).value<16:
                return False
            entries.append((as_sid(ace.value+8),ct.c_uint32.from_address(ace.value+4).value))
        who=_account()
        return bool(who and _policy(_ADMIN,entries,who))
    finally:
        if descriptor.value:
            free(descriptor)


def trusted_reader_source():
    """Read a valid private frame, or fail closed: never ask for elevation here."""
    import os
    if os.name!="nt":
        return None
    import ctypes as ct
    from ctypes import wintypes as wt
    try:
        kernel=ct.WinDLL("kernel32.dll",use_last_error=True,winmode=0x800)
        aclapi=ct.WinDLL("advapi32.dll",use_last_error=True,winmode=0x800)
        op=kernel.OpenFileMappingW
        op.argtypes=(wt.DWORD,wt.BOOL,wt.LPCWSTR); op.restype=wt.HANDLE
        close=kernel.CloseHandle
        close.argtypes=(wt.HANDLE,); close.restype=wt.BOOL
        map_view=kernel.MapViewOfFile
        map_view.argtypes=(wt.HANDLE,wt.DWORD,wt.DWORD,wt.DWORD,ct.c_size_t);map_view.restype=wt.LPVOID
        unmap=kernel.UnmapViewOfFile
        unmap.argtypes=(wt.LPVOID,);unmap.restype=wt.BOOL
        handle=op(_READ,False,_MAP)
        if not handle:
            return None
        try:
            if not _protected(handle,kernel,aclapi):
                return None
            view=map_view(handle,4,0,0,_CAPACITY)
            if not view:
                return None
            try:
                for attempt in range(2):
                    before=ct.c_uint32.from_address(view).value
                    if before==0:
                        break
                    if before&1:
                        continue
                    raw=ct.string_at(view,_CAPACITY)
                    after=ct.c_uint32.from_address(view).value
                    if before==after and before==int.from_bytes(raw[:4],"little"):
                        return _read_block(raw)
                return None
            finally:
                unmap(view)
        finally:
            close(handle)
    except (OSError,AttributeError,ValueError,OverflowError):
        return None

class _LeaseSignals:
    """Own exactly two private one-bit events. The elevated process only waits."""
    def __init__(self):
        self.lock=threading.Lock()
        self.key=None
        self.handles=None
        self.kernel=None

    def _close(self):
        self.key=None
        if self.handles is not None:
            close=self.kernel.CloseHandle
            for handle in self.handles:close(handle)
        self.handles=self.kernel=None

    def close(self):
        with self.lock:self._close()

    def _create(self,frame):
        import ctypes as ct
        from ctypes import wintypes as wt
        P=ct.c_void_p
        kernel=ct.WinDLL("kernel32.dll",use_last_error=True,winmode=0x800)
        adv=ct.WinDLL("advapi32.dll",use_last_error=True,winmode=0x800)
        user=_account()
        if not user:return False
        class Security(ct.Structure):
            _fields_=[("length",wt.DWORD),("descriptor",P),("inherit",wt.BOOL)]
        convert=adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes=(wt.LPCWSTR,wt.DWORD,ct.POINTER(P),ct.POINTER(wt.DWORD));convert.restype=wt.BOOL
        create=kernel.CreateEventW
        create.argtypes=(ct.POINTER(Security),wt.BOOL,wt.BOOL,wt.LPCWSTR);create.restype=wt.HANDLE
        kernel.CloseHandle.argtypes=(wt.HANDLE,);kernel.CloseHandle.restype=wt.BOOL
        kernel.SetEvent.argtypes=(wt.HANDLE,);kernel.SetEvent.restype=wt.BOOL
        free=kernel.LocalFree;free.argtypes=(P,);free.restype=P
        ptr=P()
        if not convert("O:"+user+"D:P(A;;0x001F0003;;;"+user+")",1,ct.byref(ptr),None):return False
        found=[]
        try:
            sec=Security(ct.sizeof(Security),ptr,False)
            for marker in ("Stop","Pulse"):
                ct.set_last_error(0)
                name="Local\\AISyncHub.CpuSensors."+marker+".711."+frame.token
                handle=create(ct.byref(sec),marker=="Stop",False,name)
                status=ct.get_last_error()
                if handle:found.append(handle)
                if not handle or status==183: # refuse a preexisting object instead of accepting its grant
                    return False
            self.handles=tuple(found);self.kernel=kernel;self.key=(frame.pid,frame.token)
            return True
        finally:
            free(ptr)
            if self.handles is None:
                for handle in found:kernel.CloseHandle(handle)

    def signal(self,frame,stop=False):
        if type(frame) is not LeaseFrame:return False
        key=(frame.pid,frame.token)
        try:
            with self.lock:
                if self.key!=key:
                    if stop:return False
                    self._close()
                    if not self._create(frame):return False
                return bool(self.kernel.SetEvent(self.handles[0 if stop else 1]))
        except (OSError,AttributeError,ValueError,OverflowError):
            return False

_signals=_LeaseSignals()

def keep_lease(frame):
    """Only receives a frame from the authenticated page-file mapping in Reader."""
    return _signals.signal(frame)

def close_lease():
    _signals.close()

def stop_lease(expected_cpu, expected_state):
    """A local one-way cancellation, bound to the same verified host and nonce."""
    import time
    current=decode_state(trusted_reader_source(),expected_cpu,int(time.time()*1000))
    if current is None or (current.pid,current.token)!=(expected_state.pid,expected_state.token):
        return False
    return _signals.signal(current,True)

def _sensor_file_version(path, *, installed):
    """Hash-pinned helper file; installed copy must be a single protected file."""
    import hashlib, os, stat
    if os.name!="nt":return None
    try:
        for item in (path,*path.parents):
            if item.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return None
        meta=path.stat()
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink!=1 or path.resolve(strict=True)!=path:
            return None
        if installed:
            if meta.st_size not in (HELPER_BYTES,2148864,2150400):return None
            if any(sibling!=path for sibling in path.parent.iterdir()):return None
        elif meta.st_size!=HELPER_BYTES:
            return None
        with path.open("rb") as f:
            digest=hashlib.file_digest(f,"sha256").hexdigest()
        return "current" if digest==HELPER_SHA else "legacy" if installed and digest in LEGACY_SHAS else None
    except (OSError,ValueError):
        return None

def reviewed_sensor_version():
    """Return the exact approved layout and era of the installed Program Files helper."""
    from pathlib import Path
    return _sensor_file_version(Path(r"C:\Program Files\AI Sync Hub Sensors\HubCpuSensors.exe"), installed=True)

def bundled_sensor_path():
    from pathlib import Path
    return Path(__file__).resolve().parents[1]/"sensors"/"HubCpuSensors.exe"

def bundled_sensor_version():
    """The helper shipped inside the application; launched elevated only to install or update."""
    return _sensor_file_version(bundled_sensor_path(), installed=False)

def sensor_helper_version():
    """'current' (installed), 'bundled' (will self-install), 'legacy' or None."""
    installed=reviewed_sensor_version()
    if installed=="current":return "current"
    if bundled_sensor_version()=="current":return "bundled"
    return installed

def reviewed_sensor_present():
    return sensor_helper_version() in ("current","bundled")
