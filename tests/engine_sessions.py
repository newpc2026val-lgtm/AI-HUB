"""Bounded session views; signed offline cases never send any prompt or start a tool."""
from pathlib import Path
import json,sys,tempfile,threading,time,unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.append(str(ROOT));sys.path.append(str(ROOT/"tests"))
from core.chat import Bridge
from core.opencode import EngineError,SignedOfflineRuntime,relative_label
SIGNED="--signed" in sys.argv
if SIGNED:sys.argv.remove("--signed")
MODEL={"id":"echo-test","providerID":"synthetic"}

class Views(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-views-");self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.b=Bridge(self.root);self.addCleanup(self.b.close)
    def req(self,op,**args):return self.b.request(dict(op=op,**args))
    def start(self):
        d=self.req("connect",engine="synthetic");self.b.backend.delay=.01
        self.sid=self.req("create",model=MODEL,title="Demo")["selected"]
        return d
    def test_overview_does_not_include_conversation(self):
        self.start();o=self.req("overview")
        self.assertEqual(set(o),{"engine","connected","status","catalog","discovery","sessions"})
        self.assertEqual(set(o["catalog"]),{"providers","models"})
        self.assertEqual(set(o["sessions"][0]),{"id","title","status"})
        self.assertNotIn("INTERNAL",json.dumps(o))
    def test_project_and_diff_explicit_redaction(self):
        self.start();self.assertEqual(self.req("state")["project"]["state"],"not-requested")
        p=self.req("projectInfo")["project"];self.assertTrue(p["registered"]);self.assertEqual(p["worktrees"],["worktrees/demo"])
        self.assertNotIn(str(self.root),json.dumps(p))
        self.b.backend.data[self.sid]["diff"]=[dict(file="lib/main.py",status="modified",additions=3,deletions=2,patch="SENSITIVE"),
            dict(file="../outside",patch="SENSITIVE"),dict(file=".env",patch="SENSITIVE")]
        d=self.req("sessionDiff",sid=self.sid)["current"]
        self.assertEqual(d["filesState"],"ready");self.assertEqual(d["files"],[dict(file="lib/main.py",status="modified",additions=3,deletions=2)])
        self.assertNotIn("SENSITIVE",json.dumps(d))
        for s in ("../x","C:/Windows/x","//example/f","bad.key","a/.git/z","/root","abc:stream"):
            self.assertIsNone(relative_label(s))
    def test_variant_agent_changes_without_prompt(self):
        d=self.start();self.assertEqual(d["catalog"]["models"][0]["variants"],["fixture-low"])
        for bad in ("missing",""):
            with self.assertRaises(EngineError):self.req("switchModel",sid=self.sid,model=dict(MODEL,variant=bad))
        variant=dict(MODEL,variant="fixture-low");self.assertEqual(self.req("switchModel",sid=self.sid,model=variant)["current"]["model"],variant)
        self.assertEqual(self.req("switchAgent",sid=self.sid,agent="fixture-build")["current"]["agent"],"fixture-build")
        self.assertEqual(self.b.backend.submissions,0)
    def test_tool_format_projection(self):
        self.start();self.req("prompt",sid=self.sid,text="/format")
        end=time.monotonic()+3
        while time.monotonic()<end:
            row=self.req("state")["current"]
            if row["status"]=="succeeded":break
            time.sleep(.01)
        msg=row["messages"][-1]
        self.assertEqual(msg["parts"],[{"type":"tool","label":"read","status":"completed"}]);self.assertIn("const ok",msg["text"])
        self.assertNotIn("INTERNAL",json.dumps(msg))
    def test_permission_presentation_and_scope(self):
        self.start();r=self.b.sessions[self.sid]
        r["pending"]=[dict(id="fake",sessionID=self.sid,action="read",resources=["../outside"],message="DO-NOT-SHOW")]
        ui=self.req("state")["current"]["pending"][0]
        self.assertEqual(ui["resources"],[]);self.assertFalse(ui["canAllowOnce"]);self.assertNotIn("DO-NOT-SHOW",json.dumps(ui))
        with self.assertRaisesRegex(EngineError,"tools-disabled"):self.req("reply",sid=self.sid,rid="fake",decision="once")

    def test_older_pages_stay_local_to_granted_workspace(self):
        from engine_workflows import MockRuntime
        work=self.root/"Second";work.mkdir();b=Bridge(self.root,_picker=lambda:work,_runtime_factory=MockRuntime)
        self.addCleanup(b.close);ws=b.request({"op":"chooseWorkspace"})["workspace"]
        b.request(dict(op="connect",engine="opencode-workspace",workspaceId=ws["id"],confirm=True))
        for i in range(22):b.client.create("old "+str(i),MODEL,"fixture-build",True)
        outside=b.client.create("must not list",MODEL,"fixture-build",True)
        b.backend.fixture.data[outside["id"]]["info"]["location"]={"directory":str(self.root)}
        d=b.request({"op":"discover"});self.assertTrue(d["sessionPage"]["hasMore"]);self.assertEqual(len(d["sessions"]),19)
        self.assertNotIn("must not list",str(d["sessions"]))
        with self.assertRaisesRegex(EngineError,"session-page"):
            b.request(dict(op="loadMoreSessions",workspaceId=ws["id"],cursor="do-not-accept-frontend-cursor"))
        d=b.request(dict(op="loadMoreSessions",workspaceId=ws["id"]))
        self.assertFalse(d["sessionPage"]["hasMore"]);self.assertEqual(len(d["sessions"]),22)
        self.assertEqual(len(b.request({"op":"discover"})["sessions"]),22)

    @unittest.skipUnless(SIGNED,"explicit genuine offline engine CRUD test")
    def test_genuine_no_inference_session(self):
        e=SignedOfflineRuntime(self.root)
        try:
            a=e.client;row=a.create("Disposable no-inference session",None,"build",True);sid=row["id"]
            try:
                self.assertEqual(row["permissions"],[dict(action="*",resource="*",effect="deny")])
                self.assertEqual(a.history(sid),[]);self.assertEqual(a.diff(sid),[]);self.assertEqual(a.pending(sid),[])
                self.assertEqual(a.project_info(sid)["name"],Path(a.directory).name)
                a.set_agent(sid,"plan");self.assertEqual(a.session(sid)["data"]["agent"],"plan")
                a.rename(sid,"Verified");self.assertEqual(a.session_state(sid)["title"],"Verified")
                # Ask the real policy directly; this evaluates the named resource, never reads or executes it.
                ans=a.session(sid,"POST",{"action":"read","resources":["sample.txt"]},"/permission")
                self.assertEqual(ans["data"]["effect"],"deny");self.assertEqual(a.pending(sid),[])
            finally:a.delete(sid)
            self.assertEqual(a.sessions()["data"],[])
        finally:e.close()
if __name__=="__main__":unittest.main(verbosity=2)
