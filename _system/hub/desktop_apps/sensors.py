"""Read-only local hardware sources. No installation, driver writes or registry edits.
Windows CPU counters and WDDM. Optional installed NVIDIA NVML enriches supported boards.
https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceQueries.html
"""
from __future__ import annotations

import ctypes as c
import math
import os
from pathlib import Path
import re
import struct
import time
import threading
from collections import deque
from dataclasses import dataclass, field

from .cpu_telemetry import decode_frame, decode_state, keep_lease, close_lease, trusted_reader_source
from .core_temp_provider import Feed, SOURCE as ALCPU_SOURCE


@dataclass(frozen=True)
class Sample:
    name: str
    temp: float | None
    values: dict
    cores: tuple = ()


@dataclass
class History:
    """Session statistics in Celsius. Never confuse a previous sample with live data."""
    latest: Sample | None = None
    when: float = 0
    valid: bool = False
    count: int = 0
    total: float = 0
    low: float | None = None
    high: float | None = None
    # Timestamp + real observations. A gap prevents joining a graph across sleep.
    trace: deque = field(default_factory=lambda: deque(maxlen=360))
    series: deque = field(default_factory=lambda: deque(maxlen=360))
    core_load_stats: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    seen: set = field(default_factory=set)

    def add(self, data, now):
        if self.latest and self.latest.name != data.name:
            self.clear()
        # Start new temperature statistics on source loss/restart. Independent
        # CPU load/frequency and GPU panel history must not be discarded.
        old_epoch = self.latest.values.get("_alcpu_epoch") if self.latest else None
        if old_epoch is not None and old_epoch != data.values.get("_alcpu_epoch"):
            self.count = self.total = 0
            self.low = self.high = None
            self.trace.clear()
            self.series = deque(((t, None, load, power) for t, _, load, power in self.series),
                                maxlen=self.series.maxlen)
            self.metrics = {k:v for k,v in self.metrics.items() if not k.startswith("temperature:")}
            self.seen.discard("core_temperatures")
        self.latest, self.when, self.valid = data, now, True
        self.seen.update(k for k,v in data.values.items() if v is not None and v != "" and not isinstance(v,bool))
        if any(v is not None for v in data.cores):
            self.seen.add("core_load")
        self.trace.append(data.temp)
        self.series.append((now, data.temp, data.values.get("load"), data.values.get("power")))
        for key in ("clock", "load", "power", "fan", "mem_clock", "mem_temp", "vram", "vram_load", "rpm","tdie","tctl_tdie","tctl",*(f"tccd{i}" for i in range(8))):
            value = data.values.get(key)
            if value is not None:
                low, high, total, count = self.metrics.get(key, (value, value, 0, 0))
                self.metrics[key] = (min(low, value), max(high, value), total+value, count+1)
        if data.temp is not None:
            self.count += 1
            self.total += data.temp
            self.low = min(self.low, data.temp) if self.low is not None else data.temp
            self.high = max(self.high, data.temp) if self.high is not None else data.temp
        for i, v in enumerate(data.values.get("core_temperatures") or ()):
            if number(v, -20, 155) is not None:
                k="temperature:"+str(i)
                a,b,total,n=self.metrics.get(k,(v,v,0,0))
                self.metrics[k]=(min(a,v),max(b,v),total+v,n+1)
        for i, load in enumerate(data.cores):
            if load is not None:
                low, high, total, count = self.core_load_stats.get(i,(load,load,0,0))
                self.core_load_stats[i] = (min(low,load), max(high,load), total+load, count+1)

    def gap(self, now):
        if self.series and self.series[-1][1:] != (None, None, None):
            self.trace.append(None)
            self.series.append((now, None, None, None))

    def stale(self, now, interval):
        return not self.valid or now - self.when > max(4, interval * 2 + 1)

    def clear(self):
        self.count = self.total = 0
        self.low = self.high = None
        self.trace.clear()
        self.series.clear()
        self.core_load_stats.clear()
        self.metrics.clear()
        self.seen.clear()


def number(raw, lo=0, hi=10**7):
    try:
        value = float(raw)
        if math.isfinite(value) and lo <= value <= hi:
            return value
    except (TypeError, ValueError):
        pass
    return None



def core_groups():
    """Return processor group and bits per real core, not one core per SMT thread."""
    if os.name != "nt" or c.sizeof(c.c_void_p) != 8:
        return ()
    query = c.windll.kernel32.GetLogicalProcessorInformationEx
    query.argtypes = (c.c_int, c.c_void_p, c.POINTER(c.c_uint32))
    length = c.c_uint32()
    query(0, None, c.byref(length))   # RelationProcessorCore
    if not 48 <= length.value <= 1048576:
        return ()
    info = c.create_string_buffer(length.value)
    if not query(0, info, c.byref(length)) or length.value > c.sizeof(info):
        return ()
    offset, cores, assigned = 0, [], set()
    while offset < length.value:
        if offset+48 > length.value:
            return ()
        relation, size = struct.unpack_from("<II", info, offset)
        if relation != 0 or size < 48 or size+offset > length.value:
            return ()
        count, mask, group = struct.unpack_from("<HQH", info, offset+30)
        if count != 1 or not mask:
            return ()
        ids = tuple((group, i) for i in range(64) if mask & (1 << i))
        if assigned.intersection(ids):
            return ()
        assigned.update(ids)
        cores.append(ids)
        offset += size
    return tuple(sorted(cores))


class _PdhValue(c.Structure):
    _fields_ = [("status", c.c_uint32), ("reading", c.c_double)]


class CoreCounters:
    """Built-in Windows PDH, one query across logical processors. No WMI or shell."""
    def __init__(self, cores):
        self.cores, self.handles = cores, []
        self.p = p = c.WinDLL("pdh.dll", winmode=0x800)
        handle, ref = c.c_void_p, c.POINTER(c.c_void_p)
        p.PdhOpenQueryW.argtypes = (c.c_wchar_p, c.c_size_t, ref)
        p.PdhAddEnglishCounterW.argtypes = (handle, c.c_wchar_p, c.c_size_t, ref)
        p.PdhCollectQueryData.argtypes = (handle,)
        p.PdhGetFormattedCounterValue.argtypes = (handle, c.c_uint32, c.c_void_p, c.POINTER(_PdhValue))
        p.PdhCloseQuery.argtypes = (handle,)
        self.perf = self.effective = None
        self.query = handle()
        if p.PdhOpenQueryW(None, 0, c.byref(self.query)):
            raise OSError("PDH query unavailable")
        try:
            for core in cores:
                siblings = []
                for group, bit in core:
                    path = rf"\Processor Information({group},{bit})\% Processor Time"
                    counter = handle()
                    if p.PdhAddEnglishCounterW(self.query, path, 0, c.byref(counter)):
                        raise OSError("Windows counter unavailable")
                    siblings.append(counter)
                self.handles.append(siblings)
            # Matches the independent tool: processor performance × rated frequency.
            # A failed optional counter must not cost us working load counters.
            perf = handle()
            if not p.PdhAddEnglishCounterW(self.query, r"\Processor Information(_Total)\% Processor Performance", 0, c.byref(perf)):
                self.perf=perf
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.query:
            self.p.PdhCloseQuery(self.query)
            self.query = None

    def read(self):
        self.effective=None
        if not self.query or self.p.PdhCollectQueryData(self.query):
            return ()
        if self.perf:
            data=_PdhValue()
            if (not self.p.PdhGetFormattedCounterValue(self.perf,0x8200,None,c.byref(data))
                    and data.status in (0,1)):
                self.effective=number(data.reading,0,500)
        totals = []
        for siblings in self.handles:
            readings = []
            for counter in siblings:
                data = _PdhValue()
                if (self.p.PdhGetFormattedCounterValue(counter,0x200,None,c.byref(data))
                        or data.status not in (0,1) or number(data.reading,0,100) is None):
                    break
                readings.append(data.reading)
            totals.append(sum(readings)/len(siblings) if len(readings)==len(siblings) else None)
        return tuple(totals)


# The only factory profile below is the exact CPU in the requested reference.
# https://www.amd.com/en/support/downloads/drivers.html/processors/ryzen/ryzen-3000-series/amd-ryzen-5-3600.html
# This is not sensor data. Never use the factory TDP/Tjmax as observed watts/temperature.
def amd_3600(name, vendor):
    return vendor == "AuthenticAMD" and name in ("AMD Ryzen 5 3600", "AMD Ryzen 5 3600 6-Core Processor")


def published_temperatures(data, count):
    """Read an optional, already-published local snapshot only; never load a provider."""
    if len(data)!=4740 or not count or not 1 <= count <= 128:
        return {}
    cores, sockets=struct.unpack_from("<II", data, 1536)
    fahrenheit, relative, _, power=data[2684:2688]
    if cores!=count or sockets!=1 or fahrenheit not in (0,1) or relative!=0:
        return {}
    temps=struct.unpack_from("<%df"%cores,data,1544)
    if fahrenheit:
        temps=tuple((v-32)*5/9 for v in temps)
    if not all(number(v,0.1,145) is not None for v in temps):
        return {}
    vid,clock,bus,multiplier=struct.unpack_from("<4f",data,2568)
    fields={"core_temperatures":temps,"source":"Windows · Core Temp"}
    if number(vid,.2,2.5) is not None:
        fields["vid"]=vid
    if number(clock,100,10000) is not None:
        fields["clock"]=clock
        if number(bus,30,500) and number(multiplier,1,120) and abs(bus*multiplier-clock)<100:
            fields.update(bus_mhz=bus,multiplier=multiplier)
    if power==1:
        watts=number(struct.unpack_from("<f",data,3204)[0],0,1500)
        if watts is not None:
            fields["power"]=watts
    return fields


def passive_snapshot(count):
    """Optional read-only compatibility with the owner's CoreTemp.pyw source.
    No process launches, no driver, no registry writes, and no assumption that
    a CPU core reading is the same channel as Tdie or a chiplet sensor.
    """
    if os.name!="nt" or not count:
        return {}
    dll=c.WinDLL("kernel32.dll",winmode=0x800)
    dll.OpenFileMappingW.argtypes=[c.c_uint32,c.c_int,c.c_wchar_p]
    dll.OpenFileMappingW.restype=c.c_void_p
    dll.MapViewOfFile.argtypes=[c.c_void_p,c.c_uint32,c.c_uint32,c.c_uint32,c.c_size_t]
    dll.MapViewOfFile.restype=c.c_void_p
    dll.UnmapViewOfFile.argtypes=dll.CloseHandle.argtypes=[c.c_void_p]
    for name in ("CoreTempMappingObjectEx",r"Global\CoreTempMappingObjectEx"):
        handle=dll.OpenFileMappingW(4,0,name)
        if not handle:
            continue
        try:
            view=dll.MapViewOfFile(handle,4,0,0,4740)
            if view:
                try:
                    return published_temperatures(c.string_at(view,4740),count)
                finally:
                    dll.UnmapViewOfFile(view)
        finally:
            dll.CloseHandle(handle)
    return {}


def pawnio_registration():
    """A one-shot read of documented service metadata, not a driver/device access test."""
    if os.name != "nt":
        return "unsupported"
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\PawnIO", 0,
                            winreg.KEY_QUERY_VALUE) as service:
            kind, kind_type = winreg.QueryValueEx(service, "Type")
            start, start_type = winreg.QueryValueEx(service, "Start")
        if kind_type != winreg.REG_DWORD or start_type != winreg.REG_DWORD or kind != 1:
            return "unknown"
        if start == 4:
            return "disabled"
        return "registered" if start in (0,1,2,3) else "unknown"
    except FileNotFoundError as exc:
        # A missing value is corrupt/incomplete metadata, not an absent service.
        return "absent" if 'service' not in locals() and (getattr(exc,"winerror",None)==2 or exc.errno==2) else "unknown"
    except (OSError, ImportError, ValueError, AttributeError):
        return "unknown"


def lhm_cpu_values(readings, parent):
    """Interpret only published Ryzen sensors, with their precise native roles."""
    result={}
    levels={"Core (Tdie)":3,"Core (Tctl/Tdie)":2,"Core (Tctl)":1}
    temperature=None
    cores={}
    for host, kind, name, value in readings:
        if host!=parent or not isinstance(name,str):
            continue
        if kind=="Temperature":
            value=number(value,-20,155)
            if value is not None:
                if name in levels and (temperature is None or levels[name]>temperature[0]):
                    temperature=(levels[name],name,value)
                match=re.fullmatch(r"(?:CPU )?CCD([1-8]) \(Tdie\)",name)
                if match:
                    result["tccd"+str(int(match[1])-1)]=value
                core=re.fullmatch(r"Core #([1-9]|[12][0-9]|3[0-2])",name)
                if core:
                    cores[int(core.group(1))-1]=value
        elif kind=="Power" and name=="Package":
            value=number(value,0,1100)
            if value is not None:
                result["power"]=value
        elif kind=="Voltage" and name in ("Core (SVI2 TFN)","Core (SVI3 TFN)"):
            value=number(value,0.1,2.5)
            if value is not None:
                result["core_voltage"]=value
        elif kind=="Voltage" and name=="CPU Core":
            value=number(value,0.1,2.5)
            if value is not None:
                result["vid"]=value
        elif kind=="Clock" and name in ("Cores (Average Effective)","Cores (Average)","Bus Speed"):
            value=number(value,0,15000)
            if value is not None:
                result[{"Cores (Average Effective)":"effective","Cores (Average)":"clock","Bus Speed":"bus_mhz"}[name]]=value
    if temperature is not None:
        _,label,value=temperature
        result["package_temperature"]=value
        result["temp_kind"]={"Core (Tdie)":"Tdie","Core (Tctl/Tdie)":"Tctl / Tdie","Core (Tctl)":"Tctl"}[label]
        if label=="Core (Tdie)":
            result["tdie"]=value
        elif label=="Core (Tctl/Tdie)":
            result["tctl_tdie"]=value
        else:
            result["tctl"]=value
    if cores:
        # Only measured per-core sensors (SMU PM table); missing indices stay None.
        result["core_temperatures"]=tuple(cores.get(i) for i in range(max(cores)+1))
    return result


def verified_companion_reading(text, expected_cpu, now_ms):
    frame=decode_frame(text,expected_cpu,now_ms)
    if not frame:
        return {}
    decoded=lhm_cpu_values(frame.rows,"/amdcpu/0")
    if decoded and "package_temperature" not in decoded:
        ccd=[(v,k) for k,v in decoded.items() if re.fullmatch(r"tccd[0-7]",k)]
        if ccd:
            peak, key=max(ccd)
            decoded["summary_temperature"]=peak
            decoded["temp_kind"]="Tccd #"+key[-1]
    cores=[v for v in (decoded.get("core_temperatures") or ()) if v is not None]
    if decoded.get("package_temperature") is None and decoded.get("summary_temperature") is None and cores:
        decoded["summary_temperature"]=max(cores)
        decoded["temp_kind"]="Ядро"
    if decoded.get("package_temperature") is not None or decoded.get("summary_temperature") is not None:
        decoded["temp_source"]="Hub · LibreHardwareMonitor / PawnIO"
        return decoded
    return {}


class LibreSensors:
    """Optional local, read-only WMI observer; never loads or starts third-party code."""
    def __init__(self, model):
        self.model=model.casefold().split()
        self.sample=()
        self.closed=threading.Event()
        self.worker=threading.Thread(target=self._loop,name="cpu-vendor-sensors",daemon=True)
        self.worker.start()

    def _loop(self):
        # COM objects stay on this daemon. A missing or hung provider cannot delay
        # Windows/NVIDIA data, Hub's startup, the Qt event loop or shutdown.
        try:
            import pythoncom
            from win32com.client import Dispatch
            pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
        except Exception:
            return
        try:
            service=None
            while not self.closed.is_set():
                try:
                    if service is None:
                        service=Dispatch("WbemScripting.SWbemLocator").ConnectServer(".","root\\LibreHardwareMonitor")
                    parent=None
                    for i,item in enumerate(service.ExecQuery(
                        "SELECT Name, Identifier, HardwareType FROM Hardware WHERE HardwareType = 'Cpu'",
                        "WQL",0x30)):
                        if i>=16:
                            break
                        ident=str(item.Identifier)
                        # Windows view currently represents the system's primary Ryzen CPU.
                        candidate=str(item.Name).casefold().split()
                        model=[word for word in self.model if word not in ("amd","ryzen(tm)","processor","6-core","8-core","12-core","16-core")]
                        if ident=="/amdcpu/0" and model and all(word in candidate for word in model):
                            parent=ident
                            break
                    if parent is None:
                        self.sample=()
                    else:
                        rows=[]
                        for i,item in enumerate(service.ExecQuery(
                            "SELECT Parent, SensorType, Name, Value FROM Sensor WHERE Parent = '/amdcpu/0'",
                            "WQL",0x30)):
                            if i>=128:
                                break
                            rows.append((item.Parent,item.SensorType,item.Name,item.Value))
                        decoded=lhm_cpu_values(rows,parent)
                        self.sample=(time.monotonic(),decoded) if decoded else ()
                except Exception:
                    service=None
                    self.sample=()
                if self.closed.wait(1.25 if self.sample else 16):
                    break
        finally:
            service=None
            pythoncom.CoUninitialize()

    def read(self):
        snap=self.sample
        return snap[1].copy() if snap and time.monotonic()-snap[0]<4.5 else {}

    def close(self):
        self.closed.set()


class WindowsCpu:
    """Native read-only counters; core membership is not inferred from thread count."""
    def __init__(self):
        self.ticks = self.counters = self.libre = None
        self.alcpu = Feed()
        self.groups = ()
        self.name = "CPU"
        self.info = {"source":"Windows", "threads":os.cpu_count()}
        if os.name != "nt":
            return
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                self.name = " ".join(winreg.QueryValueEx(key, "ProcessorNameString")[0].split())[:100] or "CPU"
                try:
                    self.info["rated_clock"]=number(winreg.QueryValueEx(key,"~MHz")[0],100,10000)
                except (ValueError,OSError):
                    pass
                vendor = winreg.QueryValueEx(key,"VendorIdentifier")[0]
                self.info["amd3600"] = amd_3600(self.name, vendor)
                self.info["amd"] = vendor == "AuthenticAMD"
                cpu_id = winreg.QueryValueEx(key,"Identifier")[0]
                match = re.fullmatch(r".*Family (\d+) Model (\d+) Stepping (\d+)", cpu_id)
                if match:
                    family,model,step=map(int,match.groups())
                    self.info["signature"]=" / ".join(match.groups())
                    if family<=270 and model<256 and step<16:
                        base=min(family,15)
                        ident=((family-base)<<20)|((model>>4)<<16)|(base<<8)|((model&15)<<4)|step
                        self.info["cpuid"]=f"0x{ident:06X}"
                    self.info["stepping"]=str(step)
                    if self.info["amd3600"] and self.info.get("cpuid")=="0x870F10":
                        self.info["stepping"]="MTS-B0"
                    if self.info["amd3600"]:
                        self.info.update(platform="Socket AM4 (1331)", litho="7 nm", factory_tdp=65, critical=95, ccd_count=1)
        except (OSError, AttributeError, TypeError):
            pass
        try:
            self.groups = core_groups()
            if self.groups:
                self.info["cores"] = len(self.groups)
                # Keep counter memory and setup costs bounded on high-density servers.
                if sum(map(len,self.groups)) <= 256:
                    self.counters = CoreCounters(self.groups)
        except (OSError, AttributeError, ValueError, struct.error):
            pass

        # The built-in package reader and optional per-core source are exclusive.
        # The ALCPU source is never started from Hub.
        self.direct_ryzen=bool(self.info.get("amd") and "ryzen" in self.name.casefold())

    def close(self):
        close_lease()
        if self.libre:
            self.libre.close()
        if self.counters:
            self.counters.close()
            self.counters = None
        self.ticks = None

    @staticmethod
    def load(previous, current):
        if previous is None:
            return None
        idle, kernel, user = (b-a for a, b in zip(previous, current))
        # GetSystemTimes: kernel also contains the idle ticks.
        ticks = kernel + user
        if ticks <= 0 or min(idle, kernel, user) < 0 or idle > ticks:
            return None
        return 100.0 * (ticks-idle) / ticks

    def read(self, mode="hub", provider_ready=True):
        if os.name != "nt":
            return {}
        values = self.info.copy()
        count = values["threads"]
        if count and count <= 64:
            times = [c.c_uint64() for _ in range(3)]
            if c.windll.kernel32.GetSystemTimes(*(c.byref(n) for n in times)):
                current = tuple(n.value for n in times)
                values["load"] = self.load(self.ticks, current)
                self.ticks = current
            # ProcessorInformation (11): Windows P-state reports, not effective clocks.
            try:
                parts = ((c.c_uint32 * 6) * count)()
                if not c.windll.powrprof.CallNtPowerInformation(11, None, 0, c.byref(parts), c.sizeof(parts)):
                    speeds = {n[0]:n[2] for n in parts if 0<n[2]<30000 and n[0]<count}
                    if len(speeds) == count:
                        values["clock"] = sum(speeds.values())/count
                        if self.groups and all(group==0 and bit<count for ids in self.groups for group,bit in ids):
                            values["core_clocks"] = tuple(sum(speeds[b] for _,b in ids)/len(ids) for ids in self.groups)
            except (OSError, AttributeError):
                pass
        loads = ()
        if self.counters:
            try:
                loads = self.counters.read()
                if self.counters.effective is not None and self.info.get("rated_clock"):
                    values["effective"]=number(self.counters.effective*self.info["rated_clock"]/100,0,15000)
            except (OSError, AttributeError, ValueError):
                pass
        if values.get("load") is None and loads and None not in loads:
            values["load"] = sum(v*len(ids) for v,ids in zip(loads,self.groups))/sum(map(len,self.groups))
        feed=trusted_reader_source() if self.direct_ryzen else None
        now_ms=int(time.time()*1000)
        state=decode_state(feed,self.name,now_ms) if feed else None
        if state is not None:
            values["_cpu_sensor_lease"]=state
        if mode=="coretemp":
            # Leave any old lease to expire; never read our own CPU sensor or
            # request renewed hardware time while an external source is selected.
            status, temperatures = self.alcpu.read(self.name, values.get("cores"),
                                                  ready=provider_ready and state is None)
            values["_alcpu_state"]=status
            if temperatures is not None:
                values.update(core_temperatures=temperatures, temp_source=ALCPU_SOURCE,
                              _alcpu_epoch=self.alcpu.generation)
            return {"cpu0":Sample(self.name,max(temperatures) if temperatures else None,values,loads)}
        self.alcpu.reset()
        # The reviewed helper reads sensors through PawnIO directly and never opens Core Temp's
        # shared memory, so a running Core Temp (or another monitor) must not suppress readings.
        if state is not None:
            keep_lease(state)  # only an existing authenticated lease, never requests elevation
        local=verified_companion_reading(feed,self.name,now_ms) if state is not None and state.reading is not None else {}
        if local:
            # This path never uses or starts Core Temp and never re-labels CCD as package or core.
            values.update(local)
            if "clock" in local and local.get("bus_mhz",0)>0:
                ratio=local["clock"]/local["bus_mhz"]
                if 1<=ratio<=160:
                    values["multiplier"]=ratio
            peak=values.get("package_temperature",values.get("summary_temperature"))
        elif self.direct_ryzen:
            peak=None
        else:
            try:
                values.update(passive_snapshot(values.get("cores")))
            except (OSError, AttributeError, ValueError, struct.error):
                pass
            # Do not estimate Tdie or CCD from package ratings / core averages.
            peak=max((x for x in (values.get("core_temperatures") or ()) if x is not None),default=None)
            lhm=self.libre.read() if self.libre else {}
            if lhm:
                values.update({k:v for k,v in lhm.items() if k not in ("effective","power","bus_mhz") or values.get(k) is None})
            if values.get("package_temperature") is not None:
                peak=values["package_temperature"]
                values["temp_source"]="Libre Hardware Monitor"
        return {"cpu0":Sample(self.name,peak,values,loads)}



class _Adapter(c.Structure):
    _fields_ = (("handle", c.c_uint32), ("luid", c.c_uint32 * 2),
                ("sources", c.c_uint32), ("precise", c.c_uint32))

class _Enum(c.Structure):
    _fields_ = (("count", c.c_uint32), ("items", c.POINTER(_Adapter)))

class _Query(c.Structure):
    _fields_ = (("handle", c.c_uint32), ("kind", c.c_uint32),
                ("payload", c.c_void_p), ("length", c.c_uint32))

class _Perf(c.Structure):
    # D3DKMT_ADAPTER_PERFDATA, 64-bit d3dkmthk.h. Power is a percentage, NOT watts.
    _fields_ = (("physical", c.c_uint32), ("memory_hz", c.c_uint64),
                ("other_clocks", c.c_uint64 * 4), ("rpm", c.c_uint32),
                ("power_pct10", c.c_uint32), ("temp_deci_c", c.c_uint32), ("state", c.c_ubyte))


def wddm():
    """Windows display-driver telemetry, including non-NVIDIA adapters when exposed.

    https://learn.microsoft.com/windows-hardware/drivers/ddi/d3dkmthk/ns-d3dkmthk-_d3dkmt_adapter_perfdata
    Query only the first physical device in each logical adapter. Never guess a
    hardware temperature from power, clock, firmware thresholds or utilization.
    """
    if (os.name != "nt" or c.sizeof(c.c_void_p) != 8 or c.sizeof(_Adapter) != 20 or
            c.sizeof(_Perf) != 64 or _Perf.temp_deci_c.offset != 56):
        return {}
    gdi = c.WinDLL("gdi32.dll", winmode=0x800)
    enum, query, close = gdi.D3DKMTEnumAdapters2, gdi.D3DKMTQueryAdapterInfo, gdi.D3DKMTCloseAdapter
    enum.argtypes, query.argtypes, close.argtypes = [c.POINTER(_Enum)], [c.POINTER(_Query)], [c.POINTER(c.c_uint32)]
    info, devices = _Enum(), {}
    if enum(c.byref(info)) or not 1 <= info.count <= 256:
        return {}
    capacity = info.count
    entries = (_Adapter * capacity)()
    info.items = entries
    if enum(c.byref(info)):
        return {}
    handles = [item.handle for item in entries[:min(capacity, info.count)] if item.handle]
    try:
        for handle in handles:
            def read(kind, buffer):
                payload = _Query(handle, kind, c.addressof(buffer), c.sizeof(buffer))
                return query(c.byref(payload)) == 0
            flags = c.c_uint32()
            if read(15, flags) and flags.value & 4:  # KMTQAITYPE_ADAPTERTYPE.SoftwareDevice
                continue
            perf = _Perf()
            if not read(62, perf):
                continue
            temp = number(perf.temp_deci_c / 10, 0.1, 180)
            if temp is None:
                continue
            strings = c.create_unicode_buffer(260 * 4)
            name = strings[:260].split("\0",1)[0].strip() if read(8, strings) else ""
            address = (c.c_uint32 * 3)()
            pci = None
            if read(6, address) and address[0]<256 and address[1]<32 and address[2]<8:
                pci = "%02X:%02X.%d" % tuple(address)
            devices["gpu"+str(len(devices))] = Sample(name[:100] or "GPU", temp, {"pci": pci,
                "source": "Windows WDDM", "rpm": number(perf.rpm, 1, 100000),
                "mem_clock": number(perf.memory_hz / 1e6, 1, 50000)})
    finally:
        for handle in handles:
            close(c.byref(c.c_uint32(handle)))
    return devices


class _NvPci(c.Structure):
    _fields_=(
        ("legacy",c.c_char*16),("domain",c.c_uint),("bus",c.c_uint),("device",c.c_uint),
        ("device_subsystem",c.c_uint),("subsystem",c.c_uint),("bus_id",c.c_char*32),
    )


class Nvml:
    """Read-only installed NVIDIA library. Never starts a helper process."""
    def __init__(self):
        buf = c.create_unicode_buffer(32768)
        if os.name!="nt" or not 0<c.windll.kernel32.GetSystemDirectoryW(buf,len(buf))<len(buf):
            raise OSError("System directory unavailable")
        library=Path(buf.value)/"nvml.dll"
        if not library.is_file() or library.is_symlink() or library.resolve()!=library:
            raise OSError("NVIDIA NVML not available")
        lib=c.WinDLL(str(library),winmode=0x00000800)
        if lib.nvmlInit_v2()!=0:
            raise OSError("NVML initialization failed")
        self.lib=lib
        self.static={}

    def close(self):
        if self.lib is not None:
            self.lib.nvmlShutdown()
            self.lib=None
        self.static.clear()

    def read(self):
        lib=self.lib
        size=c.c_uint()
        if lib.nvmlDeviceGetCount_v2(c.byref(size))!=0 or size.value>32:
            raise OSError("NVML board list unavailable")
        out={}
        for index in range(size.value):
            key="gpu"+str(index)
            handle=c.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(index,c.byref(handle)) or not handle.value:
                continue

            def read(name,*args,as_=c.c_uint):
                dst=as_()
                method=getattr(lib,"nvmlDeviceGet"+name,None)
                if method is not None and method(handle,*args,c.byref(dst))==0:
                    return dst.value if hasattr(dst,"value") else tuple(dst)
                return None

            def text(name):
                dst=c.create_string_buffer(128)
                method=getattr(lib,"nvmlDeviceGet"+name,None)
                if method is not None and method(handle,dst,len(dst))==0:
                    return dst.value.decode("ascii","replace").strip()[:100]
                return None

            if key not in self.static:
                default=read("PowerManagementDefaultLimit")
                address=_NvPci()
                get_pci=getattr(lib,"nvmlDeviceGetPciInfo_v3",None)
                pci=device_id=None
                if get_pci is not None and get_pci(handle,c.byref(address))==0:
                    raw=address.bus_id.decode("ascii","ignore").strip().upper()
                    pci=raw if re.fullmatch(r"[0-9A-F]{4,8}:[0-9A-F]{2}:[0-9A-F]{2}.[0-7]",raw) else None
                    device_id=f"{address.device_subsystem & 65535:04X}:{address.device_subsystem >>16:04X}"
                self.static[key]=(text("Name") or "NVIDIA GPU",{
                    "source":"NVIDIA NVML", "pci":pci,"device_id":device_id,
                    "bios":text("VbiosVersion"),"shader_cores":number(read("NumGpuCores"),1,300000),
                    "spec_power":default/1000 if default else None,
                    "slow":number(read("TemperatureThreshold",1),1,200),
                    "stop":number(read("TemperatureThreshold",0),1,200),
                    "max_clock":number(read("MaxClockInfo",0),1,20000),
                })
            name,static=self.static[key]
            values=static.copy()
            util=read("UtilizationRates",as_=c.c_uint*2)
            mem=read("MemoryInfo",as_=c.c_uint64*3)
            watts=read("PowerUsage")
            values.update(
                load=number(util[0],0,100) if util else None,
                vram_load=number(util[1],0,100) if util else None,
                clock=number(read("ClockInfo",0),1,20000),
                mem_clock=number(read("ClockInfo",2),1,30000),
                power=number(watts/1000,0,1500) if watts is not None else None,
                vram=mem[2]/1048576 if mem else None,
                vram_total=mem[0]/1048576 if mem else None,
                fan=number(read("FanSpeed"),0,100),
                bus_width=number(read("CurrPcieLinkWidth"),1,64),
                bus_gen=number(read("CurrPcieLinkGeneration"),1,8),
            )
            if name in ("NVIDIA GeForce GTX 1070","GeForce GTX 1070"):
                values.setdefault("litho","16 nm")
                if values["shader_cores"] is None:
                    values["shader_cores"]=1920
            temp=number(read("Temperature",0),0,180)
            out[key]=Sample(name,temp,values)
        return out


class Reader:
    """One private worker, no external service, process, driver install or writes."""
    def __init__(self):
        self.cpu=None
        self.nv=None
        self.recheck=0
        self.wddm_t=0
        self.windows_boards={}

    def close(self):
        if self.nv:
            self.nv.close()
            self.nv=None
        if self.cpu:
            self.cpu.close()
            self.cpu=None
        self.wddm_t=self.recheck=0
        self.windows_boards={}

    def __call__(self, mode="hub", provider_ready=True):
        now=time.monotonic()
        result={}
        try:
            if self.cpu is None:
                self.cpu=WindowsCpu()
            result.update(self.cpu.read(mode, provider_ready))
        except (OSError,ValueError,AttributeError,OverflowError,TypeError,struct.error,IndexError):
            pass

        if now>=self.wddm_t:
            self.wddm_t=now+2
            try:
                self.windows_boards=wddm()
            except (OSError,ValueError,AttributeError,OverflowError,TypeError,struct.error,IndexError):
                self.windows_boards={}
        if self.nv is None and now>=self.recheck:
            try:
                self.nv=Nvml()
            except (OSError,ValueError,AttributeError,OverflowError,TypeError,struct.error,IndexError):
                self.recheck=now+30
        enriched={}
        if self.nv:
            try:
                enriched=self.nv.read()
            except (OSError,ValueError,AttributeError,OverflowError,TypeError,struct.error,IndexError):
                self.nv.close();self.nv=None;self.recheck=now+30
        try:
            result.update(combine_boards(enriched,self.windows_boards))
        except (ValueError,AttributeError,TypeError,IndexError,KeyError):
            result.update(enriched or self.windows_boards)
        return result


def combine_boards(nvidia, windows):
    if not nvidia:
        return windows
    result = dict(nvidia)
    known = {}
    for key, board in nvidia.items():
        pci = str(board.values.get("pci","")).upper()
        if re.fullmatch(r"[0-9A-F]{4,8}:[0-9A-F]{2}:[0-9A-F]{2}\.[0-7]",pci):
            known.setdefault(pci[-7:],[]).append(key)
    for other in windows.values():
        pci = other.values.get("pci")
        keys = known.get(pci, [])
        if len(keys)==1 and sum(v.values.get("pci")==pci for v in windows.values())==1:
            key = keys[0]
            board = nvidia[key]
            if board.name.casefold()==other.name.casefold():
                vals = dict(board.values)
                vals["rpm"] = other.values.get("rpm")
                if vals.get("mem_clock") is None:
                    vals["mem_clock"]=other.values.get("mem_clock")
                if board.temp is None:
                    vals["temp_source"] = "Windows WDDM"
                result[key] = Sample(board.name, board.temp if board.temp is not None else other.temp, vals)
        elif not keys and other.name != "GPU" and "nvidia" not in other.name.casefold():
            # Don't discard a second, non-NVIDIA graphics adapter.
            idx = 0
            while "gpu"+str(idx) in result:
                idx += 1
            result["gpu"+str(idx)] = other
    return result
