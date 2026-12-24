"""One-file consent proof, Windows only; no agent tools or real accounts used."""
from pathlib import Path
import os,sys,tempfile,time,unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.append(str(ROOT));sys.path.append(str(ROOT/"tests"))
from core.chat import Bridge,_safe_document,_pin_document
from core.opencode import EngineError,SignedOfflineRuntime
from engine_workflows import MockRuntime,MODEL,SIGNED

class OneFile(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-perm-");self.addCleanup(td.cleanup)
        self.root=Path(td.name);self.work=self.root/"work";self.work.mkdir()
        self.doc=self.work/"design.md";self.doc.write_text("Disposable document","utf8")
        self.pick=self.doc
        self.b=Bridge(self.root,_picker=lambda:self.work,_file_picker=lambda _:self.pick,_runtime_factory=MockRuntime)
        self.addCleanup(self.b.close)
    def req(self,op,**kwargs):return self.b.request(dict(op=op,**kwargs))
    def workspace(self):
        self.w=self.req("chooseWorkspace")["workspace"]["id"]
        self.req("connect",engine="opencode-workspace",workspaceId=self.w,confirm=True)
        self.b.backend.fixture.authenticated=True;self.req("discover")
    def grant(self):
        d=self.req("chooseReadFile",workspaceId=self.w,confirm=True)
        self.assertNotIn(str(self.work),str(d["readGrant"]))
        return d["readGrant"]["id"]
    def session(self):
        self.workspace();g=self.grant()
        s=self.req("create",model=MODEL,agent="fixture-build",title="one-file",workspaceId=self.w,readGrantId=g,confirmTools=True)
        self.sid=s["selected"];return s
    def pending(self):
        self.req("prompt",sid=self.sid,text="/permission",confirm=True)
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            row=self.req("state")["current"]
            if row["pending"]:return row["pending"][0]
            time.sleep(.015)
        self.fail("No request")
    def test_default_does_not_grant_any_tool(self):
        self.workspace();g=self.grant()
        with self.assertRaisesRegex(EngineError,"read-file-confirm"):
            self.req("create",model=MODEL,agent="fixture-build",title="no",workspaceId=self.w,readGrantId=g)
        s=self.req("create",model=MODEL,agent="fixture-build",title="none",workspaceId=self.w)
        self.assertFalse(s["capabilities"]["canAllowTools"])
        self.assertEqual(s["current"]["toolPolicy"],"none")
    def test_picker_scope_and_cancel(self):
        self.workspace()
        for bad in (self.root/"other.md",self.work/"tokens.txt",self.work/"script.exe"):
            bad.write_text("test","utf8");self.pick=bad
            with self.assertRaises(EngineError):self.grant()
        self.pick=None
        self.assertIsNone(self.req("chooseReadFile",workspaceId=self.w,confirm=True)["readGrant"])
        with self.assertRaisesRegex(EngineError,"read-file-confirm"):self.req("chooseReadFile",workspaceId=self.w,confirm=True,path=str(self.doc))
    def test_regular_file_and_stable_path(self):
        sibling=self.work/"clone.md";os.link(self.doc,sibling)
        with self.assertRaisesRegex(EngineError,"read-file-type"):_safe_document(self.doc,self.work)
        sibling.unlink()
        with _pin_document(self.doc,self.work):
            with self.assertRaises(PermissionError):
                with self.doc.open("a"):pass
            self.assertEqual(self.doc.read_text("utf8"),"Disposable document")
        with self.doc.open("a"):pass
    def test_confirm_once_and_explicit_revoke(self):
        s=self.session()
        self.assertEqual(s["current"]["toolPolicy"],"chosen-file");self.assertIsNone(s["readGrant"])
        p=self.pending();self.assertTrue(p["canAllowOnce"]);self.assertEqual(p["resources"],["design.md"])
        with self.assertRaisesRegex(EngineError,"read-file-confirm"):self.req("reply",sid=self.sid,rid=p["id"],decision="once")
        self.req("reply",sid=self.sid,rid=p["id"],decision="once",workspaceId=self.w,confirm=True)
        deadline=time.monotonic()+3
        while self.req("state")["current"]["active"] and time.monotonic()<deadline:time.sleep(.02)
        self.assertNotIn(self.sid,self.b._read_pins)
        self.req("revokeReadFile",sid=self.sid,workspaceId=self.w,confirm=True)
        p=self.pending();self.assertFalse(p["canAllowOnce"])
        with self.assertRaisesRegex(EngineError,"tools-disabled"):
            self.req("reply",sid=self.sid,rid=p["id"],decision="once",workspaceId=self.w,confirm=True)
        self.req("reply",sid=self.sid,rid=p["id"],decision="reject")
        self.assertEqual(self.b.backend.fixture.decisions,["once","reject"])
    def test_revalidate_latest_scope_not_renderer_hint(self):
        self.session();p=self.pending()
        self.b.backend.fixture.data[self.sid]["pending"][0]["resources"].append("another.txt")
        with self.assertRaisesRegex(EngineError,"tools-disabled"):
            self.req("reply",sid=self.sid,rid=p["id"],decision="once",workspaceId=self.w,confirm=True)
        self.assertFalse(self.b.backend.fixture.decisions)

    def test_changed_file_requires_new_chooser(self):
        self.workspace();g=self.grant()
        self.doc.write_text("Different owned contents after choosing.",encoding="utf8")
        with self.assertRaisesRegex(EngineError,"read-file-changed"):
            self.req("create",model=MODEL,agent="fixture-build",title="unread",workspaceId=self.w,readGrantId=g,confirmTools=True)
        self.assertFalse(self.b.backend.fixture.data)

    def test_replaced_session_policy_blocks_model_even_when_confirmed(self):
        self.session();f=self.b.backend.fixture
        f.data[self.sid]["info"]["permissions"]=[{"action":"*","resource":"*","effect":"allow"}]
        with self.assertRaisesRegex(EngineError,"session-policy-changed"):self.req("prompt",sid=self.sid,text="no",confirm=True)
        self.assertEqual(f.submissions,0)

    @unittest.skipUnless(SIGNED,"explicit signed engine consent test")
    def test_genuine_ask_once_is_not_saved(self):
        e=SignedOfflineRuntime(self.root)
        try:
            a=e.client;root=Path(a.directory);doc=root/"proof.md";doc.write_text("Disposable proof","utf8")
            sid=a.create("Consent contract",None,"build",True,doc)["id"]
            try:
                for action,file,effect in (("read",doc,"ask"),("read",doc,"ask"),("read",root/"another.md","deny"),("edit",doc,"deny")):
                    ans=a.session(sid,"POST",{"action":action,"resources":[file.as_posix()]},"/permission")["data"]
                    self.assertEqual(ans["effect"],effect)
                    pend=a.pending(sid)
                    if effect=="ask":
                        self.assertEqual(len(pend),1);self.assertTrue(self.b._exact_read(pend[0],doc))
                        a.reply(sid,pend[0]["id"],"once")
                    self.assertFalse(a.pending(sid))
                self.assertFalse(a.history(sid))  # No prompt or model call was made.
            finally:a.delete(sid)
        finally:e.close()
if __name__=="__main__":unittest.main(verbosity=2)
