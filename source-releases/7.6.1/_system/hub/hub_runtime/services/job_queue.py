# -*- coding: utf-8 -*-
"""Adaptive admission for local, previously authorized tasks only.

CPU and RAM pressure reduce or pause new admissions. No commands, executors,
permission scopes, tunnel capabilities or remote routes are created here.
"""
import ctypes
import hashlib
import os
import threading
import time

IS_WIN = os.name == "nt"


def _norm_cmd(command):
    if isinstance(command, (list, tuple)):
        command = " ".join(str(x) for x in command)
    return " ".join(str(command or "").split()).strip().lower()


class _CpuMeter:
    """Завантаження процесора без psutil (Windows: GetSystemTimes; інше: /proc/stat)."""

    def __init__(self):
        self._last = None
        self._value = None
        self._ts = 0.0

    def _sample(self):
        if IS_WIN:
            idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                raise OSError('CPU meter unavailable')
            return idle.value, kernel.value + user.value
        with open("/proc/stat") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        return idle, sum(parts)

    def percent(self):
        now = time.monotonic()
        if now - self._ts < 1.0:
            return self._value
        try:
            cur = self._sample()
        except Exception:
            self._value = self._last = None
            self._ts = now
            return None
        self._value = None
        if self._last:
            d_idle = cur[0] - self._last[0]
            d_total = cur[1] - self._last[1]
            if d_total > 0:
                self._value = max(0.0, min(100.0, 100.0 * (1.0 - d_idle / d_total)))
        self._last = cur
        self._ts = now
        return self._value



class Pressure:
    """A soft limit, always below the existing hard cap. No worker thread."""
    def __init__(self, cpu, memory, clock=time.monotonic, cores=None):
        self.cpu, self.memory, self.clock = cpu, memory, clock
        self.cores = max(1, cores or os.cpu_count() or 1)
        self.last = -10.0
        self.capacity = 1
        self.samples = 0
        self.level = "sampling"
        self.cpu_used = self.ram_used = None
        self._recover = 0

    def sample(self, cap, ceiling):
        cap = min(max(1, int(cap)), max(1,self.cores//2), 3)
        ceiling = min(92,max(1,int(ceiling)))
        now = self.clock()
        self.capacity = min(self.capacity,cap)
        if now-self.last < 1:
            return self.capacity
        self.last = now
        try:
            cpu = self.cpu.percent()
            if getattr(self.cpu, "_last", True) is None:
                cpu = None
        except (OSError, ValueError, TypeError):
            cpu = None
        try:
            m = self.memory() or {}
            total, free = m.get("total",0),m.get("free",0)
            ram = (1-free/total)*100 if total>0 and 0<=free<=total else None
        except (OSError, ValueError, TypeError, AttributeError):
            ram = None
        self.samples += 1
        self.cpu_used = None if cpu is None or self.samples<2 else round(cpu,1)
        self.ram_used = None if ram is None else round(ram,1)
        # A limit only affects admission. Never suspend or kill live work.
        if ram is not None and (ram>=92 or free<min(512*1024**2,total*.10)):
            target, reason = 0, "ram"
        elif cpu is not None and cpu>=ceiling:
            target, reason = 0, "cpu"
        elif cpu is None or ram is None or self.samples<2:
            target, reason = 1, "sampling"
        elif ram>=84 or cpu>=ceiling-12:
            target, reason = 1, "busy"
        elif ram>=75 or cpu>=ceiling-25:
            target, reason = min(cap,2), "busy"
        else:
            target, reason = cap,"normal"
        if target <= self.capacity:
            self.capacity,self.level,self._recover = target,reason,0
        else:
            if self.capacity==0 and (ram is None or cpu is None or ram>=86 or cpu>=max(ceiling-8,ceiling*.8)):
                self._recover = 0
            else:
                self._recover += 1
                self.level="recovering"
                if self._recover>=3:
                    self.capacity += 1
                    self._recover=0
                    self.level=reason if self.capacity>=target else "recovering"
        return self.capacity


class ExecGate:
    """Bounded admission for already permitted work; this class grants no access.

    The host remains responsible for authorizing and timing out each operation.
    Admission can only reduce the host's existing concurrency. There is neither
    a worker service nor an endpoint to submit, replay or bypass an approval.
    """
    def __init__(self, max_parallel=3, reuse_seconds=45, cpu_limit=92, log=None, memory=None):
        self.max_parallel = min(3,max(1,int(max_parallel)))
        self.reuse_seconds = min(45,max(0,reuse_seconds))
        self.cpu_limit = min(92,max(1,int(cpu_limit)))
        self.log = log
        self.cpu = _CpuMeter()
        self.pressure=Pressure(self.cpu, memory or (lambda: {}))
        self._cv = threading.Condition()
        self._running, self._actors, self._recent = {}, {}, {}
        self._queue = []
        self._last_turn = {}
        self._epoch = self._serial = 0
        self.stats = dict(runs=0,shared=0,cached=0,waited=0,expired=0,cancelled=0,limited=0)

    @staticmethod
    def key_for(command, cwd=None, shell=None):
        # Preserve case and argument boundaries. Equal-looking labels are not
        # interchangeable work, nor are identifiers from different tenants.
        raw=repr((command,os.path.abspath(cwd) if cwd else "",shell))
        return hashlib.sha256(raw.encode("utf-8","replace")).hexdigest()

    def _prune(self):
        now=time.monotonic()
        for k, (ts, _r, _a) in list(self._recent.items()):
            if now-ts>self.reuse_seconds:
                self._recent.pop(k,None)
        while len(self._recent)>16:
            self._recent.pop(next(iter(self._recent)))

    def invalidate(self):
        # Never reuse an answer across a profile change or data mutation.
        with self._cv:
            self._recent.clear()
            self._epoch += 1
            self._cv.notify_all()

    def _limit(self):
        return self.pressure.sample(self.max_parallel,self.cpu_limit)

    def _turn(self):
        # Oldest unserved actor first, FIFO within each actor. No head-of-line
        # blocking if the first actor is currently running.
        return min((e for e in self._queue if e["actor"] not in self._actors),
                   key=lambda e: (self._last_turn.get(e["actor"],e["ticket"]),e["ticket"]), default=None)

    def snapshot(self):
        with self._cv:
            now=time.monotonic()
            capacity=self._limit()
            return {
                "max_parallel":min(3,max(1,self.max_parallel)),
                "effective":capacity,
                "cpu":self.pressure.cpu_used,
                "ram":self.pressure.ram_used,
                "pressure":self.pressure.level,
                "running":[{"actor":r["actor"],"label":r["label"][:160],"seconds":int(now-r["started"]),"sharing":r["waiters"]} for r in self._running.values()],
                "queued":[{"actor":q["actor"],"label":q["label"][:160],"seconds":int(now-q["since"])} for q in self._queue],
                "stats":dict(self.stats),
            }

    def run(self, actor, command, runner, cwd=None, shell=None, label="", dedupe=True,
            timeout_wait=600, *, tenant=None, cancel=None):
        """Existing host callbacks only. Cancellation and deadlines cover the queue."""
        actor=str(actor or "anon")
        t0=time.monotonic()
        until=t0+min(600,max(0,float(timeout_wait)))
        label=label or _norm_cmd(command)[:200]
        def reject(kind):
            self.stats[kind]+=1
            text={"limited":"Черга зайнята. Повторіть пізніше.",
                  "expired":"Час очікування в черзі минув.",
                  "cancelled":"Дію скасовано до початку."}[kind]
            return dict(returncode=-1,stdout="",stderr=text,timed_out=kind=="expired",
                        duration=0.0,queued_seconds=int(time.monotonic()-t0),queue_reason=kind)
        with self._cv:
            self._prune()
            self._serial+=1
            ticket=self._serial
            epoch=self._epoch
            # A display name alone is not a security scope. Only explicitly
            # scoped, reviewed operations may coalesce or reuse results.
            dedupe=bool(dedupe and isinstance(tenant,str) and tenant.strip())
            scope=str(tenant) if dedupe else actor
            key=(epoch,scope,self.key_for(command,cwd,shell),0 if dedupe else ticket)
            if cancel and cancel.is_set():
                return reject("cancelled")
            if (len(self._queue)+sum(s["waiters"] for s in self._running.values())>=24 or
                    sum(q["actor"]==actor for q in self._queue)>=5):
                return reject("limited")
            entry={"actor":actor,"label":label[:160],"since":t0,"ticket":ticket}
            self._queue.append(entry)
            waited=False
            try:
                while True:
                    now=time.monotonic()
                    if cancel and cancel.is_set():
                        return reject("cancelled")
                    if now>=until:
                        return reject("expired")
                    if dedupe and epoch==self._epoch:
                        hit=self._recent.get(key)
                        if hit and now-hit[0]<=self.reuse_seconds and hit[2]!=actor:
                            self.stats["cached"]+=1
                            return dict(hit[1],cached=True)
                        cur=self._running.get(key)
                        if cur:
                            self._queue.remove(entry)
                            cur["waiters"]+=1
                            self._cv.notify_all()
                            try:
                                while not cur["done"]:
                                    if (cancel and cancel.is_set()) or epoch!=self._epoch:
                                        return reject("cancelled")
                                    left=until-time.monotonic()
                                    if left<=0:
                                        return reject("expired")
                                    self._cv.wait(min(.25,left))
                                if epoch!=self._epoch or cancel and cancel.is_set():
                                    return reject("cancelled")
                                if time.monotonic()>=until:
                                    return reject("expired")
                                self.stats["shared"]+=1
                                return dict(cur["result"] or {},shared=True)
                            finally:
                                cur["waiters"]-=1
                    if epoch!=self._epoch:
                        return reject("cancelled")
                    if len(self._running)<self._limit() and self._turn() is entry:
                        break
                    waited=True
                    self._cv.wait(min(.25,until-now))
            finally:
                if entry in self._queue:
                    self._queue.remove(entry)
                if actor not in self._actors and not any(e['actor']==actor for e in self._queue):
                    self._last_turn.pop(actor,None)
                self._cv.notify_all()
            if waited:self.stats["waited"]+=1
            self._last_turn[actor]=self._serial
            self._serial+=1
            slot={"actor":actor,"label":label[:160],"started":time.monotonic(),"waiters":0,"result":None,"done":False}
            self._running[key]=slot
            self._actors[actor]=key
        res=None
        try:
            res=runner()
            if not isinstance(res,dict):res={"result":res}
            return res
        except Exception as e:
            res=dict(returncode=-1,stdout="",stderr=f"Помилка виконання: {e}",timed_out=False,duration=0.0)
            return res
        finally:
            with self._cv:
                self._running.pop(key,None)
                self._actors.pop(actor,None)
                if not any(q["actor"]==actor for q in self._queue):
                    self._last_turn.pop(actor,None)
                if res is not None:
                    res.setdefault("queued_seconds",int(slot["started"]-t0))
                slot["result"]=dict(res or {})
                slot["done"]=True
                if (res is not None and dedupe and epoch==self._epoch and self.reuse_seconds and
                        not res.get("timed_out") and res.get("returncode",0)==0):
                    self._recent[key]=(time.monotonic(),dict(res),actor)
                    self._prune()
                self.stats["runs"]+=1
                self._cv.notify_all()
