"""Real local author contract tests. All files, values and sessions here are fabricated."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.registry import Registry,manifest,pack
from core.workspace import asset
EX=ROOT/"docs/examples/local-focus-panel.json";RAW=EX.read_bytes();CONFIG=json.loads(RAW);ID=CONFIG["id"]
class Workspace(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory(prefix="local-ws-",dir=ROOT/"tests");self.root=Path(self.temp.name);self.reg=Registry(self.root)
    self.local=self.reg.local/ID;self.local.mkdir();self.file=self.local/"module.json";self.file.write_bytes(RAW)
 def tearDown(self): self.temp.cleanup()
 def row(self,mid=ID):return next(m for m in self.reg.snapshot()["items"] if m["id"]==mid)
 def event(self,op,mid=ID,**fields):
    r=self.row(mid);return self.reg.act({"op":op,"id":mid,"pin":r["pin"],"revision":self.reg.snapshot()["revision"],**fields})
 def enable(self,mid=ID):self.event("enable",mid)
 def edit(self,key,val,mid=ID):self.event("workspace-set",mid,field=key,value=val)
 def test_three_real_kinds_and_pin(self):
    r=self.row();self.assertTrue(r["local"]);self.assertFalse(r["enabled"])
    self.assertEqual([i["type"] for i in r["view"]["fields"]],["note","toggle","choice"])
    self.assertEqual(r["controls"],{"summary":False,"duration":"short"})
    self.assertEqual(len(r["pin"]),64);self.assertLess(len(pack(RAW)),16384)
 def test_preferences_restart_and_per_scope(self):
    self.enable();self.edit("summary",True);self.edit("duration","long")
    two=copy.deepcopy(CONFIG);newid="local.focus-2";two["id"]=newid;p=self.reg.local/newid;p.mkdir();(p/"module.json").write_text(json.dumps(two),encoding="utf8")
    self.reg=Registry(self.root);self.assertEqual(self.row()["controls"],{"summary":True,"duration":"long"})
    self.assertEqual(self.row(newid)["controls"],{"summary":False,"duration":"short"});self.enable(newid);self.edit("summary",True,newid)
    self.assertEqual(self.row(newid)["controls"]["duration"],"short")
 def test_disabled_stale_and_changed_manifest_are_denied(self):
    with self.assertRaises(ValueError):self.edit("summary",True)
    self.enable();self.edit("summary",True);oldpin=self.row()["pin"];self.event("disable")
    with self.assertRaises(ValueError):self.edit("summary",False)
    self.enable();self.assertTrue(self.row()["controls"]["summary"])
    cfg=copy.deepcopy(CONFIG);cfg["version"]="1.0.1";self.file.write_text(json.dumps(cfg),encoding="utf8")
    self.assertFalse(self.row()["enabled"]);self.assertFalse(self.row()["controls"]["summary"])
    with self.assertRaises(ValueError):self.reg.act({"op":"enable","id":ID,"pin":oldpin,"revision":self.reg.snapshot()["revision"]})
    self.enable();self.assertFalse(self.row()["controls"]["summary"])
 def test_invalid_inputs_no_partial_write(self):
    self.enable();before=self.reg.state.read_bytes()
    for k,v in [("intro",True),("summary",1),("summary","true"),("summary",None),("duration","unknown"),("unknown","short"),("duration",{}),([],True)]:
        with self.assertRaises(ValueError):self.edit(k,v)
        self.assertEqual(self.reg.state.read_bytes(),before)
    with self.assertRaises(ValueError):self.event("workspace-set",field="duration",value="short",url="http://invalid")
    with self.assertRaises(ValueError):self.event("increment")
 def test_reject_bad_declarations(self):
    def invalid(f):
        cfg=copy.deepcopy(CONFIG);f(cfg)
        with self.assertRaises(ValueError):manifest(json.dumps(cfg).encode())
    for key,val in [("id","fake.workspace"),("id","hub.temperatures"),("hubApi","1.0"),("permissions",["network"]),("contributes",["home.cards@1"]),("contributes",["sidebar.items@1","navigation.routes@1","head.inject@1"]),("script","x.js")]:
        invalid(lambda c,k=key,v=val:c.__setitem__(k,v))
    for change in [lambda f:f.clear(),lambda f:f.extend(copy.deepcopy(f)*6),lambda f:f[0].update(id="bad-id/"),lambda f:f[0].update(id=f[1]["id"]),lambda f:f[1].update(default=0),lambda f:f[2].update(default="invalid"),lambda f:f[2]["options"].append(f[2]["options"][0]),lambda f:f[2].update(options=[]),lambda f:f[0].update(text={"uk":"<svg>","en":"a"}),lambda f:f[1].update(function="run"),lambda f:f[0].update(type="script")]:
        invalid(lambda c,ch=change:ch(c["view"]["fields"]))
 def test_workspace_not_remote_or_programmatic(self):
    reg=Registry(self.root,catalog_provider=lambda:{"local.pretend":{"1.0.0":RAW}})
    self.assertIn("local-only",reg.snapshot()["issues"])
    self.assertFalse(any(m["id"]=="local.pretend" for m in reg.snapshot()["items"]))
    self.assertIsNone(asset("/workspace/../registry.py"));self.assertIsNone(asset("/workspace/host.mjs?path=x"))
    js=asset("/workspace/host.mjs")[0].decode()
    for f in ("innerHTML","eval(","fetch(","WebSocket(","document.cookie","localStorage","new Function","srcdoc") : self.assertNotIn(f,js)
    self.assertTrue(asset("/workspace/workspace.css"))
if __name__=="__main__":unittest.main(verbosity=2)
