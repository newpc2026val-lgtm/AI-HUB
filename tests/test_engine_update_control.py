"""Offline Windows policy/controller contract. Synthetic byte archives only except real localhost status test."""
import contextlib
import io
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/"tests"))
from core import engine_updates as u, engine_update_control as ctl
from test_engine_updates import bundle, fixture_probe, fixture_sign

class FixtureStore(u.UpdateStore):
    def __init__(self,root,assets):
        super().__init__(root,fixture_probe,publisher=fixture_sign)
        self.assets=assets;self.downloads=[]
    def stage_official(self,release):
        self.downloads.append(release.version)
        return self.stage(release,io.BytesIO(self.assets[release.version]))

class Policy(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="hub-control-test-",dir=ROOT/"tests")
        self.addCleanup(self.tmp.cleanup)
        self.app=Path(self.tmp.name)
        raw,self.a,_,_=bundle("2.6.7")
        b,self.b,_,_=bundle("2.7.0")
        d,self.d,_,_=bundle("2.8.0")
        self.archive=self.app/"bootstrap.zip";self.archive.write_bytes(raw)
        self.store=FixtureStore(self.app/"runtime"/"engines"/"managed",{self.a.version:raw,self.b.version:b,self.d.version:d})
        self.now=[1_800_000_000];self.calls=0;self.latest=self.b;self.busy=False;self.held=False;self.fail=None
        def discovery():
            self.calls+=1
            if self.fail: raise self.fail
            return self.latest
        @contextlib.contextmanager
        def idle():
            if self.busy:raise u.Busy("engine-store-busy")
            self.held=True
            try: yield
            finally:self.held=False
        self.control=ctl.EngineUpdateControl(self.app,store=self.store,discover=discovery,clock=lambda:self.now[0],idle_guard=idle,
                                 bootstrap=self.a,baseline_archive=self.archive)
    def act(self,op,**kw):
        return self.control.action(dict(op=op,revision=self.control.status()["revision"],**kw))
    def stages(self):
        self.assertTrue(self.act("check")["ok"]);self.assertTrue(self.act("stage")["ok"])
    def installed(self):
        self.stages();s=self.act("activate");self.assertTrue(s["ok"],s);return s
    def test01_fresh_manual_check_has_no_io(self):
        s=self.control.status();self.assertEqual((s["policy"],s["status"],s["active"]),("manual","not-checked","2.6.7"))
        self.assertFalse((self.app/"runtime").exists())
        self.assertEqual(self.control.tick(),s)
        self.assertEqual((self.calls,self.store.downloads),(0,[]))
    def test02_check_discovers_without_fetching_zip(self):
        s=self.act("check");self.assertEqual((s["status"],s["candidate"],s["staged"]),("available","2.7.0",None))
        self.assertEqual(self.store.downloads,[]);self.assertEqual(self.store.status()["revision"],0)
        self.assertTrue(s["lastChecked"].endswith("Z"))
    def test03_no_downgrade_or_false_update(self):
        self.latest=self.a;s=self.act("check")
        self.assertEqual(s["status"],"up-to-date");self.assertIsNone(s["candidate"])
        self.assertEqual(self.act("stage")["error"],"no-candidate")
    def test04_stage_only_no_activation(self):
        self.stages();s=self.control.status()
        self.assertEqual((s["active"],s["staged"],s["canRollback"]),("2.6.7","2.7.0",False))
        self.assertTrue((self.store.root/"slots"/"2.7.0"/"receipt.json").exists());self.assertEqual(self.store.status()["active"],None)
    def test05_revalidate_pin_at_manual_stage(self):
        self.act("check");self.latest=self.d
        self.assertEqual(self.act("stage")["error"],"candidate-changed");self.assertFalse(self.store.downloads)
    def test06_new_version_requires_stage(self):
        self.act("check")
        self.assertEqual(self.act("activate")["error"],"candidate-not-staged")
        self.assertIsNone(self.store.status()["active"])
    def test07_enroll_previous_and_activate_with_rollback(self):
        original=self.archive.read_bytes()
        s=self.installed();self.assertEqual((s["active"],s["previous"],s["status"]),("2.7.0","2.6.7","activated"))
        self.assertEqual(self.archive.read_bytes(),original)
        r=self.act("rollback");self.assertEqual((r["active"],r["heldVersion"],r["status"]),("2.6.7","2.7.0","rolled-back"))
        self.assertFalse(r["canRollback"]);self.assertEqual(self.act("rollback")["error"],"no-previous-release")
    def test08_no_guard_never_switches(self):
        self.stages();self.control.idle_guard=None
        self.assertEqual(self.act("activate")["error"],"host-guard-required");self.assertIsNone(self.store.status()["active"])
    def test09_live_engine_keeps_pointer(self):
        self.stages();self.busy=True
        s=self.act("activate");self.assertEqual((s["status"],s["error"]),("waiting-for-idle","engine-busy"))
        self.assertIsNone(self.store.status()["active"])
    def test10_checked_legacy_profile_never_disappears(self):
        legacy=self.control.legacy_profile;legacy.mkdir(parents=True);(legacy/"session").write_text("local fixture")
        self.stages();s=self.act("activate")
        self.assertEqual((s["status"],s["error"]),("migration-needed","legacy-profile-migration-required"))
        self.assertEqual((legacy/"session").read_text(),"local fixture");self.assertIsNone(self.store.status()["active"])
    def test11_verified_seed_and_migration_run_under_idle_guard(self):
        legacy=self.control.legacy_profile;legacy.mkdir(parents=True);(legacy/"session").write_text("historical fixture")
        called=[]
        def migrate(src,dst,old,new):
            self.assertTrue(self.held);called.append((old,new))
            if old==new: src_file=src/"session";dst_file=dst/"session"
            else: src_file=src/"hub-workspace-profile"/"session";dst_file=dst/"hub-workspace-profile"/"session";dst_file.parent.mkdir()
            shutil.copyfile(src_file,dst_file)
            return src_file.read_bytes()==dst_file.read_bytes()
        self.control.migrate=migrate;self.installed()
        with self.store.lease() as e:
            self.assertEqual((e.profile/"hub-workspace-profile"/"session").read_text(),"historical fixture")
            (e.profile/"hub-workspace-profile"/"session").write_text("new generation")
            new=e.profile
        self.act("rollback")
        with self.store.lease() as e:self.assertEqual((e.profile/"hub-workspace-profile"/"session").read_text(),"historical fixture")
        self.assertEqual((new/"hub-workspace-profile"/"session").read_text(),"new generation")
        self.assertEqual((legacy/"session").read_text(),"historical fixture")
        self.assertEqual(called,[("2.6.7","2.6.7"),("2.6.7","2.7.0")])
    def test12_missing_baseline_never_half_enrolls(self):
        self.stages();self.control.base_archive=self.app/"absent.zip"
        self.assertEqual(self.act("activate")["error"],"bootstrap-unavailable");self.assertIsNone(self.store.status()["active"])
    def test13_notify_policy_only_notifies(self):
        s=self.act("setPolicy",policy="notify");self.assertEqual(self.calls,0)
        self.now[0]+=61;s=self.control.tick()
        self.assertEqual((s["status"],s["staged"],self.calls),("available",None,1))
        self.now[0]+=10;self.control.tick();self.assertEqual(self.calls,1)
    def test14_stage_policy_never_switches(self):
        self.act("setPolicy",policy="stage");self.now[0]+=61;s=self.control.tick()
        self.assertEqual((s["staged"],s["active"]),("2.7.0","2.6.7"));self.assertIsNone(self.store.status()["active"])
    def test15_auto_supplied_candidate_waits_for_idle_without_refetch(self):
        self.act("setPolicy",policy="auto");self.now[0]+=61;self.busy=True;s=self.control.tick()
        self.assertEqual((s["status"],s["staged"]),("waiting-for-idle","2.7.0"));calls=self.calls
        self.busy=False;self.now[0]+=ctl.IDLE_RETRY+1;s=self.control.tick()
        self.assertEqual((s["status"],s["active"]),("activated","2.7.0"));self.assertEqual(self.calls,calls)
        self.assertEqual(self.store.downloads,["2.7.0"])
    def test16_rollback_suppresses_automatic_reactivation(self):
        self.installed();self.act("rollback");self.act("setPolicy",policy="auto")
        self.now[0]+=ctl.INTERVAL+1;s=self.control.tick()
        self.assertEqual(s["active"],"2.6.7");self.assertEqual(s["heldVersion"],"2.7.0")
        self.assertEqual(self.act("activate")["active"],"2.7.0")
    def test17_offline_backoff_no_repeated_network(self):
        self.act("setPolicy",policy="notify");self.fail=ConnectionError("simulated");self.now[0]+=61
        self.assertEqual(self.control.tick()["error"],"network-unavailable")
        self.assertEqual(self.calls,1);self.now[0]+=60;self.control.tick();self.assertEqual(self.calls,1)
        self.now[0]+=ctl.RETRY;self.control.tick();self.assertEqual(self.calls,2)
    def test18_renderer_never_supplies_trust(self):
        for req in ({"op":"stage","revision":0,"url":"https://other.invalid"},
                    {"op":"activate","revision":0,"signed":True},{"op":"stage","revision":0,"version":"2.7.0"},
                    {"op":"setPolicy","revision":0,"policy":"unsafe"},{"op":"check","revision":True}):
            self.assertEqual(self.control.action(req)["error"],"invalid-request")
        self.assertEqual(self.calls,0);self.assertFalse((self.app/"runtime").exists())
    def test19_stale_policy_changes_rejected(self):
        self.act("setPolicy",policy="stage")
        s=self.control.action({"op":"setPolicy","revision":0,"policy":"auto"})
        self.assertEqual((s["policy"],s["error"]),("stage","stale-revision"))
    def test20_shutdown_forbids_activation_after_pending_download(self):
        self.stages();self.control.close()
        self.assertEqual(self.act("activate")["error"],"host-guard-required");self.assertIsNone(self.store.status()["active"])
    def test21_rejected_publisher_changes_nothing(self):
        self.act("check");self.store.publisher=lambda path:False
        self.assertEqual(self.act("stage")["error"],"publisher-not-verified");self.assertIsNone(self.store.status()["active"])
    def test22_manual_mode_disables_previously_due_poll(self):
        self.act("setPolicy",policy="auto");self.act("setPolicy",policy="manual")
        self.now[0]+=ctl.INTERVAL+1;self.assertTrue(self.control.tick()["ok"]);self.assertEqual(self.calls,0)
    def test23_tampered_policy_file_fails_closed(self):
        self.act("setPolicy",policy="notify")
        p=self.control.config/"policy.json";v=json.loads(p.read_bytes());v["unknown"]=True;p.write_bytes(json.dumps(v).encode())
        self.assertEqual(self.control.tick()["error"],"update-failed");self.assertEqual(self.calls,0)
    def test24_settings_restart_uses_local_metadata_only(self):
        self.stages();self.act("setPolicy",policy="notify")
        other=ctl.EngineUpdateControl(self.app,store=self.store,bootstrap=self.a,discover=lambda:1/0)
        s=other.status();self.assertEqual((s["policy"],s["staged"]),("notify","2.7.0"));self.assertTrue(s["ok"])
    def test25_active_lease_prevents_rollback(self):
        self.installed()
        with self.store.lease():
            s=self.act("rollback");self.assertEqual((s["error"],s["active"]),("engine-busy","2.7.0"))


    def test27_fresh_newer_after_rollback_retries_when_idle(self):
        self.installed()
        self.assertTrue(self.act("rollback")["ok"])
        self.act("setPolicy",policy="auto");self.latest=self.d
        self.busy=True;self.now[0]+=ctl.INTERVAL+2
        waiting=self.control.tick();self.assertEqual((waiting["heldVersion"],waiting["status"]),("2.7.0","waiting-for-idle"))
        looked=self.calls;self.busy=False;self.now[0]+=ctl.IDLE_RETRY+1
        activated=self.control.tick()
        self.assertEqual((activated["active"],activated["status"],self.calls),("2.8.0","activated",looked))


class RealRoute(unittest.TestCase):
    def test26_live_host_manual_status_and_offline_policy_change(self):
        from http.client import HTTPConnection
        with tempfile.TemporaryDirectory(prefix="session-",dir=ROOT/"tests") as tmp:
            app=Path(tmp)
            command=[sys.executable,"-I","-S","-B",str(ROOT/"pilot.py"),"--no-browser","--test",app.name[8:],"--test-stdin"]
            with subprocess.Popen(command,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
                try:
                    key=secrets.token_hex(32)
                    p.stdin.write((key+"\n").encode());p.stdin.flush()
                    origin=p.stdout.readline(256).decode().strip().rstrip("/")
                    self.assertTrue(origin.startswith("http://127.0.0.1:"))
                    port=int(origin.rsplit(":",1)[1])
                    def call(body=None,valid=True):
                        h={"X-Hub-Launch":key if valid else "invalid","X-Hub":"pilot","Origin":origin,"Content-Type":"application/json"}
                        conn=HTTPConnection("127.0.0.1",port,timeout=4)
                        try:
                            conn.request("GET" if body is None else "POST","/engine-updates",None if body is None else json.dumps(body).encode(),h)
                            res=conn.getresponse();return res.status,json.loads(res.read(16000))
                        finally:conn.close()
                    self.assertEqual(call(valid=False)[0],403)
                    code,status=call()
                    self.assertEqual((code,status["policy"],status["active"],status["lastChecked"]),(200,"manual","2.6.7",None))
                    code,bad=call({"op":"stage","revision":status["revision"],"file":"not-allowed"})
                    self.assertEqual((code,bad["ok"],bad["error"]),(200,False,"invalid-request"))
                    code,notify=call({"op":"setPolicy","policy":"notify","revision":status["revision"]})
                    self.assertEqual((code,notify["ok"],notify["policy"],notify["lastChecked"]),(200,True,"notify",None))
                    code,manual=call({"op":"setPolicy","policy":"manual","revision":notify["revision"]})
                    self.assertEqual((code,manual["ok"],manual["policy"],manual["candidate"]),(200,True,"manual",None))
                    self.assertFalse((app/"runtime"/"engines"/"managed"/"slots").exists())
                finally:
                    p.stdin.close();p.wait(timeout=12)
                self.assertEqual(p.returncode,0)


if __name__=="__main__": unittest.main(verbosity=2)
