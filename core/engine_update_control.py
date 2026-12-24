"""Host-owned OpenCode stable update policy/controller. No network at init/status (manual by default).
Staging uses only official immutable release metadata, reviewed publisher and the isolated native
canary. Settings/candidate records are local public metadata only. No renderer-specified URLs,
versions, credentials or executable paths. The Hub's normal authenticated route must wrap this API.
"""
from __future__ import annotations
import contextlib
import dataclasses
import datetime as dt
import threading
import time
from pathlib import Path
from . import engine_updates as u
from . import registry

BOOTSTRAP=u.Release("2.6.7",131273528,"f0714eb89b2dc8390b75f1a739f7ac6bd1a873b046db6673672dd9d8d939f1c2",
                    "142712108dee1656fab04c27aa0aa8602b70a017d12125b7392b04d5f6398ff6",492599242)
INTERVAL=6*3600
RETRY=15*60
IDLE_RETRY=5*60
POLICIES=("manual","notify","stage","auto")
STATUSES=("not-checked","up-to-date","available","staged","waiting-for-idle","migration-needed","activated","rolled-back","error")
ERRORS={"engine-busy","host-guard-required","profile-migration-required","legacy-profile-migration-required",
        "network-unavailable","publisher-not-verified","canary-not-compatible","no-candidate","candidate-not-staged",
        "no-previous-release","stale-revision","invalid-request","update-failed","candidate-changed","controller-busy",
        "unclean-run-recovery-required","bootstrap-unavailable","engine-policy","pinned-release-conflict","not-newer-use-rollback"}

def _fresh():
    return {"format":1,"revision":0,"policy":"manual","status":"not-checked","error":None,"checked":0,"next":0,
            "failures":0,"candidate":None,"staged":None,"hold":None,"retryApply":0}

def _iso(n):
    return dt.datetime.fromtimestamp(n,tz=dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z") if n else None

def _safe(error):
    if isinstance(error,u.Busy): return "engine-busy"
    s=str(error)
    if s in ERRORS:return s
    if s in ("not-idle","busy","engine-active","runtime-busy","session-running","active-engine","engine-store-busy"):
        return "engine-busy"
    if s in ("missing-profile-migration","initial-profile-not-verified","profile-not-verified","profile-empty"):
        return "profile-migration-required"
    if isinstance(error,(TimeoutError,ConnectionError)) or getattr(error,"reason",None) is not None:
        return "network-unavailable"
    return "update-failed"

def _default_probe(exe,blank,version):
    from .opencode import SignedOfflineRuntime
    probe=getattr(SignedOfflineRuntime,"probe_candidate",None)
    if not callable(probe):
        raise u.UpdateError("canary-not-compatible")
    return probe(exe,blank,version)

class EngineUpdateControl:
    def __init__(self,app_root,*,idle_guard=None,store=None,discover=u.discover,clock=time.time,
                 bootstrap=BOOTSTRAP,baseline_archive=None,migrate=None):
        self.root=registry.guard(Path(app_root))
        self.config=self.root/"runtime"/"engines"/"update-control"
        self.store=store if store is not None else u.UpdateStore(self.root/"runtime"/"engines"/"managed",_default_probe)
        self.discover=discover
        self.clock=clock
        self.bootstrap=bootstrap
        # Trusted native data only, independent of the renderer. Never source a profile from an account cache.
        self.base_archive=Path(baseline_archive) if baseline_archive is not None else (
                          registry.ROOT/"engines"/"opencode"/"versions"/bootstrap.version/u.ASSET)
        self.legacy_profile=self.root/"runtime"/"engines"/"hub-workspace-profile"
        if migrate is None and store is None:
            from .engine_migration import default_for
            migrate=default_for(self.root)
        self.migrate=migrate
        self.idle_guard=idle_guard
        self._mtx=threading.Lock()
        self._timer=None
        self._stop=threading.Event()

    def _load(self):
        p=registry.guard(self.config/"policy.json")
        if not p.exists():return _fresh()
        s=registry.read_json(registry.bounded(p,8192))
        u.check(type(s) is dict and set(s)==set(_fresh()) and s["format"]==1 and type(s["revision"]) is int
                and s["revision"]>=0 and s["policy"] in POLICIES and s["status"] in STATUSES and
                (s["error"] is None or s["error"] in ERRORS),"update-failed")
        for k in ("checked","next","retryApply","failures"):
            u.check(type(s[k]) is int and 0<=s[k]<4_102_444_800,"update-failed")
        if s["candidate"] is not None:u.Release(**s["candidate"])
        for k in ("staged","hold"):
            if s[k] is not None:u.version(s[k])
        return s

    def _save(self,s):
        s=dict(s,revision=s["revision"]+1)
        registry.atomic(registry.guard(self.config/"policy.json"),u.compact(s))
        return s

    def _status(self,s):
        managed=self.store.status()
        active=managed["active"] or self.bootstrap.version
        candidate=s["candidate"]["version"] if s["candidate"] else None
        return {"ok":s["error"] is None,"error":s["error"],"revision":s["revision"],"policy":s["policy"],
                "active":active,"bootstrap":self.bootstrap.version,"previous":managed["previous"],
                "candidate":candidate,"staged":s["staged"],"heldVersion":s["hold"],
                "status":s["status"],"lastChecked":_iso(s["checked"]),"nextCheck":_iso(s["next"]) if s["policy"]!="manual" else None,
                "profileMigration":"verified-known-schema" if callable(self.migrate) else "unavailable",
                "canRollback":managed["previous"] is not None and u.version(managed["previous"])<u.version(active)}

    def status(self):
        """Only local bounded metadata. No automatic HTTP, startup, key access or folder creation."""
        try:return self._status(self._load())
        except Exception:
            return {"ok":False,"error":"update-failed","revision":0,"policy":"manual","active":None,
                    "bootstrap":self.bootstrap.version,"previous":None,"candidate":None,"staged":None,
                    "heldVersion":None,"profileMigration":"unavailable","status":"error","lastChecked":None,"nextCheck":None,"canRollback":False}

    def _error(self,err):
        return {**self.status(),"ok":False,"error":err}

    @contextlib.contextmanager
    def _gate(self):
        if not self._mtx.acquire(blocking=False):
            raise u.UpdateError("controller-busy")
        try:
            registry.guard(self.config).mkdir(exist_ok=True,parents=True)
            try:
                with u.gate(self.config/"control.lock"):yield
            except u.Busy as e:
                raise u.UpdateError("controller-busy") from e
        finally:self._mtx.release()

    def _check(self,s):
        now=int(self.clock())
        s.update(checked=now,next=now+INTERVAL)
        try:
            rel=self.discover()
        except Exception as e:
            failures=min(s["failures"]+1,6)
            s.update(failures=failures,next=now+min(INTERVAL,RETRY*2**(failures-1)))
            raise u.UpdateError(_safe(e)) from None
        u.check(isinstance(rel,u.Release),"update-failed")
        current=self.store.status()["active"] or self.bootstrap.version
        s.update(failures=0,error=None)
        if u.version(rel.version)<=u.version(current):
            s.update(candidate=None,staged=None,status="up-to-date",retryApply=0)
            return None
        new=dataclasses.asdict(rel)
        if s["candidate"]!=new: s.update(staged=None,retryApply=0)
        s.update(candidate=new,status="staged" if s["staged"]==rel.version else "available")
        return rel

    def _stage(self,s,rel=None):
        u.check(s["candidate"] is not None,"no-candidate")
        checked=u.Release(**s["candidate"])
        # Do not trust a version/URL/pin received from the UI or mutable disk alone for a download.
        if rel is None:rel=self.discover()
        u.check(isinstance(rel,u.Release) and rel==checked,"candidate-changed")
        active=self.store.status()["active"] or self.bootstrap.version
        u.check(u.version(rel.version)>u.version(active),"no-candidate")
        self.store.stage_official(rel)
        s.update(staged=rel.version,status="staged",error=None)
        return rel

    def _enroll_if_needed(self):
        view=self.store.status()
        if view["active"] is not None:return
        # The original private bootstrap profile is untouched. No silent empty-profile fallback when data exist.
        legacy=registry.guard(self.legacy_profile)
        has_legacy=legacy.exists() and (not legacy.is_dir() or next(legacy.iterdir(),None) is not None)
        if has_legacy and self.migrate is None:raise u.UpdateError("legacy-profile-migration-required")
        if not registry.guard(self.base_archive).is_file():raise u.UpdateError("bootstrap-unavailable")
        self.store.stage_local(self.bootstrap,self.base_archive)
        def initialize(dest):
            inner=dest/"hub-workspace-profile"
            inner.mkdir()
            return self.migrate(legacy,inner,self.bootstrap.version,self.bootstrap.version) is True
        self.store.activate(self.bootstrap,revision=view["revision"],initialize=initialize if has_legacy else None)

    def _idle(self):
        u.check(callable(self.idle_guard),"host-guard-required")
        return self.idle_guard()

    def _activate(self,s,*,automatic):
        u.check(s["candidate"] is not None,"no-candidate")
        rel=u.Release(**s["candidate"])
        u.check(s["staged"]==rel.version,"candidate-not-staged")
        if automatic and s["hold"]==rel.version:return
        # Also excludes bootstrap/workspace starts, not only already-managed processes.
        u.check(not self._stop.is_set(),"host-guard-required")
        with self._idle():
            self._enroll_if_needed()
            u.check(not self._stop.is_set(),"host-guard-required")
            view=self.store.status()
            self.store.activate(rel,revision=view["revision"],migrate=self.migrate)
        s.update(status="activated",staged=None,candidate=None,error=None,retryApply=0,hold=None)

    def _rollback(self,s):
        with self._idle():
            view=self.store.status()
            u.check(view["previous"] is not None and u.version(view["previous"])<u.version(view["active"]),"no-previous-release")
            before=view["active"]
            self.store.rollback(revision=view["revision"])
        s.update(status="rolled-back",hold=before,staged=None,candidate=None,error=None,retryApply=0)
        # An automatic policy cannot immediately re-activate the version the owner explicitly rolled back.

    def _failure(self,s,e):
        reason=_safe(e)
        if reason in ("engine-busy","unclean-run-recovery-required"):
            s.update(status="waiting-for-idle",retryApply=int(self.clock())+IDLE_RETRY)
        elif reason in ("profile-migration-required","legacy-profile-migration-required"):
            s.update(status="migration-needed",retryApply=0)
        else:s.update(status="error",retryApply=0)
        s["error"]=reason

    def action(self,data):
        if type(data) is not dict:return self._error("invalid-request")
        op=data.get("op");rev=data.get("revision")
        if op not in ("check","stage","activate","rollback","setPolicy"):return self._error("invalid-request")
        keys={"op","policy","revision"} if op=="setPolicy" else {"op","revision"}
        if set(data)!=keys or type(rev) is not int or rev<0 or (op=="setPolicy" and data["policy"] not in POLICIES):
            return self._error("invalid-request")
        try:
            with self._gate():
                s=self._load()
                if rev!=s["revision"]:return self._error("stale-revision")
                try:
                    if op=="setPolicy":
                        s["policy"]=data["policy"];s["error"]=None
                        if s["policy"]!="manual" and s["next"]==0:s["next"]=int(self.clock())+60
                    elif op=="check":self._check(s)
                    elif op=="stage":self._stage(s)
                    elif op=="activate":self._activate(s,automatic=False)
                    else:self._rollback(s)
                except Exception as e:self._failure(s,e)
                return self._status(self._save(s))
        except Exception as e:return self._error(_safe(e))

    def _due(self,s,now):
        if s["policy"]=="manual":return False
        return s["next"]<=now or (s["policy"]=="auto" and 0<s["retryApply"]<=now and s["staged"] and s["staged"]!=s["hold"])

    def tick(self):
        """A single unattended pass; disabled by default, six-hour stable check, bounded offline backoff.
        Only policy 'auto' can switch a slot. Requires idle guard and verified data migration.
        """
        try:
            now=int(self.clock());s=self._load()
            if not self._due(s,now):return self._status(s)
            with self._gate():
                s=self._load()
                if not self._due(s,now):return self._status(s)
                try:
                    rel=self._check(s) if s["next"]<=now else None
                    if s["candidate"] and s["policy"] in ("stage","auto"):
                        ver=s["candidate"]["version"]
                        if s["staged"]!=ver: self._stage(s,rel=rel)
                        if s["policy"]=="auto" and s["hold"]!=ver:self._activate(s,automatic=True)
                except Exception as e:self._failure(s,e)
                return self._status(self._save(s))
        except Exception as e:return self._error(_safe(e))

    def start_scheduler(self):
        """Call once while Hub is running; no process, OS service, or work after Hub exits."""
        if self._timer is not None and self._timer.is_alive():return
        self._stop.clear()
        def loop():
            while not self._stop.wait(60):
                self.tick()
        self._timer=threading.Thread(target=loop,daemon=True,name="Hub stable updates")
        self._timer.start()

    def close(self):
        self._stop.set()
