"""Opt-in connection and selected-project controls. No provider traffic or real authentication."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from core.chat import Bridge, _auth_host, _method_choice, _safe_folder, _store_readonly
from core.fixture import Fixture
from core.opencode import EngineError, OpenCode, VERSION
SIGNED="--signed" in sys.argv
if SIGNED:sys.argv.remove("--signed")

MODEL={"id":"echo-test","providerID":"synthetic"}

class MockRuntime:
    version=VERSION
    def __init__(self,root,workspace,*,managed):
        self.store=managed
        self.fixture=Fixture(str(workspace),delay=.01)
        self.proc=self
        self.client=OpenCode(self.fixture.port,self.fixture.password,os.getpid(),str(workspace))
        self.client.handshake()
    def poll(self):
        return None if not self.fixture.closed.is_set() else 0
    def close(self):
        self.fixture.close()


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-flow-")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.work=self.root/"Synthetic work"
        self.work.mkdir()
        self.b=Bridge(self.root,_picker=lambda:self.work,_runtime_factory=MockRuntime)
        self.addCleanup(self.b.close)

    def req(self,op,**args):
        return self.b.request(dict(op=op,**args))

    def live(self):
        workspace=self.req("chooseWorkspace")["workspace"]
        return workspace,self.req("connect",engine="opencode-workspace",workspaceId=workspace["id"],confirm=True)

    def approve(self,live=False):
        self.req("connectionMethods",integrationID="synthetic")
        a=self.req("beginOAuth",integrationID="synthetic",methodID="device",confirm=True)
        self.assertEqual(a["connection"]["attempt"]["status"],"pending")
        self.assertNotIn("https://",json.dumps(a["connection"]))
        self.assertNotIn("attempt_",json.dumps(a["connection"]))
        if live:
            # No browser is launched. Simulate the fixture's own callback.
            with patch("os.startfile") as pop:
                self.req("openOAuth",confirm=True)
                pop.assert_called_once_with("https://hub-fixture.invalid/device")
            iid,path,_=self.b._pending_oauth
            self.b.client.integration("POST",iid,path+"/complete",{})
        else:
            with patch("os.startfile") as pop:
                self.req("openOAuth",confirm=True)
                pop.assert_not_called()
        out=self.req("pollOAuth")
        self.assertEqual(out["connection"]["attempt"]["status"],"complete")
        self.assertEqual(out["connection"]["connectedCount"],1)
        return out

    def test_native_workspace_grant(self):
        self.assertIsNone(self.req("state")["workspace"])
        with self.assertRaisesRegex(EngineError,"workspace-input"):
            self.req("chooseWorkspace",path=str(self.work))
        with self.assertRaisesRegex(EngineError,"workspace-confirm"):
            self.req("connect",engine="opencode-workspace",workspaceId="invented",confirm=True)
        ws,s=self.live()
        self.assertEqual(ws["label"],"Synthetic work")
        self.assertNotIn(str(self.work),json.dumps(s))
        self.assertFalse(s["capabilities"]["canCreate"])
        self.assertTrue(s["capabilities"]["canOAuth"])
        with self.assertRaisesRegex(EngineError,"disconnect-first"):self.req("chooseWorkspace")
        self.assertEqual(self.req("disconnect")["workspace"],ws)
        old=ws["id"]
        self.assertNotEqual(self.req("chooseWorkspace")["workspace"]["id"],old)

    def test_signin_is_explicit_methods_no_secrets(self):
        self.req("connect",engine="synthetic")
        d=self.req("connectionMethods",integrationID="synthetic")
        self.assertNotIn("INTERNAL",json.dumps(d))
        self.assertEqual([m["canBegin"] for m in d["connection"]["methods"]],[True,False])
        for extra in ({},{"confirm":False}):
            with self.assertRaises(EngineError):
                self.req("beginOAuth",integrationID="synthetic",methodID="device",**extra)
        with self.assertRaisesRegex(EngineError,"oauth-method"):
            self.req("beginOAuth",integrationID="synthetic",methodID="never-execute",confirm=True)
        with self.assertRaisesRegex(EngineError,"oauth-input"):
            self.req("beginOAuth",integrationID="synthetic",methodID="device",confirm=True,url="https://invalid.invalid")
        self.assertFalse(self.b.backend.attempts)
        self.approve()
        with self.assertRaisesRegex(EngineError,"oauth-inactive"):self.req("pollOAuth")

    def test_cancel_and_stale_credentials(self):
        self.req("connect",engine="synthetic")
        self.req("beginOAuth",integrationID="synthetic",methodID="device",confirm=True)
        with self.assertRaises(EngineError):self.req("beginOAuth",integrationID="synthetic",methodID="device",confirm=True)
        s=self.req("cancelOAuth")
        self.assertFalse(self.b.backend.attempts)
        self.assertFalse(self.b.backend.authenticated)
        self.assertEqual(s["connection"]["attempt"]["status"],"cancelled")

    def test_refuse_unknown_destination(self):
        cases=["http://github.com/login/device","file:///login","https://github.com.untrusted.invalid/",
               "https://github.com@untrusted.invalid/","https://name@github.com/","https://github.com:444/",
               "https://github.com\\@evil.invalid/","https://127.0.0.1/","https://github.com/\nsecret"]
        for u in cases:
            with self.subTest(u=u),self.assertRaises(EngineError):_auth_host(u,"github-copilot","device")
        self.assertEqual(_auth_host("https://github.com/login/device","github-copilot","device"),"github.com")
        self.assertEqual(_method_choice("opencode",{"type":"oauth","id":"device","form":[
            {"key":"server","hidden":True,"default":"https://invalid.invalid"}]}),(False,None))

    def test_public_deployment_only(self):
        form=[{"key":"deploymentType","options":[{"value":"github.com"},{"value":"enterprise"}]},
              {"key":"enterpriseUrl","type":"string"}]
        self.assertEqual(_method_choice("github-copilot",{"type":"oauth","id":"device","form":form}),(True,{"deploymentType":"github.com"}))
        self.assertEqual(_method_choice("unknown",{"type":"oauth","id":"device"}),(False,None))

    def test_selection_permissions_and_no_charge_without_confirm(self):
        ws,s=self.live()
        fixture=self.b.backend.fixture
        self.assertFalse(s["capabilities"]["canPrompt"])
        with self.assertRaises(EngineError):self.req("create",model=MODEL,title="Test",agent="fixture-build",workspaceId=ws["id"])
        s=self.approve(live=True)
        self.assertTrue(s["capabilities"]["canPrompt"])
        for args in [dict(agent="unknown",workspaceId=ws["id"]),dict(agent="fixture-build",workspaceId="wrong")]:
            with self.assertRaises(EngineError):self.req("create",model=MODEL,title="Test",**args)
        self.assertFalse(fixture.data)
        s=self.req("create",model=MODEL,title="Test",agent="fixture-build",workspaceId=ws["id"])
        sid=s["selected"]
        row=fixture.data[sid]["info"]
        self.assertEqual(row["permissions"],[dict(action="*",resource="*",effect="deny")])
        self.assertEqual(row["agent"],"fixture-build")
        self.assertEqual(row["location"]["directory"],str(self.work))
        self.assertEqual(row["metadata"]["hub.session"],"interactive-v1")
        with self.assertRaisesRegex(EngineError,"provider-confirm"):self.req("prompt",sid=sid,text="fixture")
        self.assertEqual(fixture.submissions,0)
        self.req("prompt",sid=sid,text="/permission",confirm=True)
        deadline=time.monotonic()+3
        while not self.req("state")["current"]["pending"] and time.monotonic()<deadline:time.sleep(.02)
        rid=self.req("state")["current"]["pending"][0]["id"]
        with self.assertRaisesRegex(EngineError,"tools-disabled"):
            self.req("reply",sid=sid,rid=rid,decision="once")
        self.req("reply",sid=sid,rid=rid,decision="reject")
        self.assertEqual(fixture.decisions,["reject"])
        self.assertEqual(fixture.submissions,1)

    def test_catalog_read_has_no_store_side_effect(self):
        s=_store_readonly(self.root)
        self.assertEqual(s.status()["active"],None)
        self.assertFalse((self.root/"runtime/engines/managed").exists())

    @unittest.skipUnless(SIGNED,"explicit local verified engine crash-lifecycle test")
    def test_watcher_stops_signed_engine_when_owner_host_exits(self):
        import _winapi as w
        run=('from pathlib import Path;import sys,time;sys.path.append(str(Path.cwd()));'
             'from core.opencode import SignedOfflineRuntime; eng=SignedOfflineRuntime(Path(sys.argv[1]));'
             'print(eng.proc.pid,eng.proc.proc.pid,flush=True);sys.stdin.buffer.read(1)')
        with subprocess.Popen([sys.executable,"-I","-S","-B","-c",run,str(self.root)],cwd=ROOT,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as own:
            try:
                line=own.stdout.readline(48).strip().split()
                self.assertEqual(len(line),2,"No signed engine and lifecycle watcher PIDs")
                self.assertTrue(all(x.isdigit() for x in line))
                handles=[]
                try:
                    for raw in line:handles.append(w.OpenProcess(0x100000|0x1000,False,int(raw)))
                    self.assertTrue(all(w.WaitForSingleObject(h,0)==258 for h in handles))
                    own.terminate();own.wait(timeout=8)
                    for h in handles:self.assertEqual(w.WaitForSingleObject(h,8000),0)
                finally:
                    for h in handles:w.CloseHandle(h)
            finally:
                own.stdin.close()
                if own.poll() is None:own.terminate()
                own.wait(timeout=8)
                own.stdout.close()

if __name__=="__main__":
    unittest.main(verbosity=2)
