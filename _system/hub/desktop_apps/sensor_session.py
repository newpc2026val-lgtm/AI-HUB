"""UI-independent safety state for one local Windows sensor lease. Never launches."""
from __future__ import annotations

class SensorSession:
    def __init__(self):
        self.status=None
        self.child=None
        self.remote=None  # authenticated fixed v2 page-file mapping, never arbitrary IPC
        self.started=0.0
        self.live_until=0.0
        self.had_data=False
        self.may_recheck=False
        self.phase=None  # last reported helper stage: preparing/installing/warming/reading/unavailable

    def can_request(self):
        return self.remote is None and self.child is None and self.status in (None,"ended","no_readings","inactive")

    def start(self,now):
        if not self.can_request():return False
        self.status="starting"
        self.started=now
        self.may_recheck=False
        self.had_data=False
        return True

    def receipt(self,result,now):
        # A result may carry the broker's exact waitable process handle; discard any
        # late/foreign receipt. Launching while this receipt is outstanding is forbidden.
        state=getattr(result,"state",result)
        child=getattr(result,"child",None)
        if self.status!="starting":
            if child:child.close()
            return
        self.child=child if state=="opened" else None
        if child is not None and self.child is None:child.close()
        self.status=state if state in ("opened","busy","cancelled","driver","review","inactive","failed","blocked") else "blocked"
        self.started=now
        self.may_recheck=state in ("opened","busy")

    def observe(self,frame,now,wall_ms,process_busy=None):
        """Pass None for unknown process state; an absent heartbeat never implies exit."""
        before=(self.status,self.remote,self.phase)
        if self.status=="starting" and now-self.started>90.0:
            # A consent prompt that was never answered must not leave the panel loading forever.
            self.status="inactive"
        # PySide progress results may lag; only the exact process and unexpired packet
        # can attest readings, and the reader already checked the producer object ACL.
        if self.child is not None and not self.child.alive():
            self.child.close()
            self.child=None
        if frame is not None and getattr(self.child,"pid",None) not in (None,frame.pid):
            frame=None
        if frame is not None and (frame.until_ms<=wall_ms or wall_ms-frame.timestamp_ms>4200):
            frame=None
        if frame is not None:
            self.remote=frame
            self.phase=frame.state
            self.live_until=now+max(0,min(4.2,(4_200-wall_ms+frame.timestamp_ms)/1000,
                                           (frame.until_ms-wall_ms)/1000))
            self.had_data|=frame.state=="reading"
            if self.status not in ("starting","cancelled") and self.status!="stopping":
                self.status={"warming":"opened","reading":"active","unavailable":"unavailable"}[frame.state]
            self.may_recheck=True
        elif self.remote is not None and now>=self.live_until:
            self.remote=None
            self.phase=None
        if self.remote is None and self.status in ("opened","active","unavailable","busy","stopping","detached"):
            # A defensively retained broker handle takes precedence over an unrelated
            # process enumeration result. Even explicit repeated tab clicks cannot rearm.
            if self.child is not None or process_busy is True:
                if now-self.started>=8.0 and self.status!="stopping":
                    self.status="detached"
                self.may_recheck=True
            elif process_busy is False and now-self.started>=1.5:
                self.status="ended" if self.had_data or self.status=="stopping" else "no_readings"
                self.may_recheck=False
            elif now-self.started>=8.0 and self.status!="stopping":
                self.status="detached"  # show status; fail closed until verified absent
                self.may_recheck=True
        return before!=(self.status,self.remote,self.phase)

    def begin_stop(self):
        if self.remote is None or self.status not in ("active","unavailable","opened","detached"):
            return None
        self.status="stopping"
        return self.remote

    def stop_result(self,flag):
        if not flag and self.status=="stopping":
            self.status="detached"

    def close(self):
        if self.child:
            self.child.close()
            self.child=None

