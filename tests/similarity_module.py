"""Offline registry→trusted similarity service tests. Do not use user state or external services."""
import json, os, socket, sys, threading, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core.registry import Registry, CAT, SIM_ID, pack, unpack, manifest, digest
from core.similarity import SimilarityBridge, asset
RAW=(CAT/"model-similarity-1.0.0.json").read_bytes()
class Fixture:
    """Test transport only; no external network/SDK/account."""
    def __init__(self):self.events=[];self.closed=False
    def request(self,op,p):
        self.events.append(op)
        if op=="round":return {"round":"a"*32,"reference":"2026-12-24T00:00:00Z","challenges":[
            {"prompt":"Test prompt only","expected_count":301,"ignored":"hidden"} for _ in range(p["count"])]}
        return {"used":len(p["answers"]),"reference":"2026-12-24T00:00:00Z","decision":"diagnostic","models":[
            {"id":"gpt-test","label":"Test model","probability":0},{"id":"unknown","label":"Test model 2","probability":1}],
            "validation":[{"count":301,"minimum":250,"accepted":True} for _ in p["answers"]],"ignored":p["answers"][0]}
    def close(self):self.closed=True
class Module(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="similarity-")
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)
        self.store=Registry(self.path)
        self.t=Fixture()
        self.b=SimilarityBridge(self.store,_transport_factory=lambda:self.t)
        self.addCleanup(self.b.reset)
        # This suite will fail if a route attempts to open a network socket.
        self.patch=patch.object(socket.socket,"connect",side_effect=AssertionError("offline test"))
        self.patch.start();self.addCleanup(self.patch.stop)
    def act(self,op):
        return self.store.act({"op":op,"id":SIM_ID,"revision":self.store.snapshot()["revision"]})
    def prep(self):
        self.act("install");self.act("enable")
    def send(self,op,**payload):return self.b.request({"op":op,"payload":payload})
    def test_catalog_shape_and_slots(self):
        m=next(i for i in self.store.snapshot()["items"] if i["id"]==SIM_ID)
        self.assertFalse(m["installed"]);self.assertNotIn("command",m);self.assertNotIn("value",m)
        self.assertEqual(m["contributes"],["models.footer@1","home.options@1"])
        self.assertEqual(m["permissions"],["module.network.public-reference"])
    def test_archive_and_closed_schema(self):
        z=(CAT/"model-similarity-1.0.0.zip").read_bytes()
        self.assertEqual(unpack(z,digest(z)),RAW);self.assertEqual(pack(RAW),z)
        for field,value in [("id","local.fake"),("launch","some.jar"),("worker","custom.py"),("permissions",["arbitrary"]),
                            ("contributes",["sidebar.items@1"]),("hubApi","1.0"),("view",{"type":"js"})]:
            with self.subTest(field=field),self.assertRaises(ValueError):manifest(json.dumps(dict(json.loads(RAW),**{field:value})).encode())
    def test_enable_and_recovery(self):
        self.assertEqual(self.send("round",count=3),{"error":"disabled"})
        self.act("install")
        self.assertEqual(self.send("round",count=3),{"error":"disabled"})
        self.act("enable")
        again=Registry(self.path)
        self.assertTrue(next(x for x in again.snapshot()["items"] if x["id"]==SIM_ID)["enabled"])
        with self.assertRaises(ValueError):self.act("increment")
        self.act("disable")
        self.assertEqual(self.send("round",count=1),{"error":"disabled"})
    def test_real_defaults_never_fake_a_result(self):
        self.prep()
        normal=SimilarityBridge(self.store)
        try:
            with patch("core.similarity_runtime.SLOT",self.path/"uninstalled"):
                self.assertEqual(normal.request({"op":"round","payload":{"count":3}}),{"error":"sdk"})
        finally:normal.reset()
    def test_round_verify_privacy_and_calibration(self):
        self.prep()
        for n in (1,3):
            got=self.send("round",count=n)
            self.assertEqual(len(got["challenges"]),n)
            self.assertNotIn("ignored",got["challenges"][0])
            answer="synthetic private fixture"
            result=self.send("verify",round=got["round"],answers=[answer]*n)
            self.assertEqual(result["used"],n)
            self.assertEqual([m["probability"] for m in result["models"]],[None,None] if n==1 else [0,1])
            self.assertNotIn(answer,json.dumps(result))
            self.assertNotIn(answer,self.store.state.read_text())
        self.assertEqual(self.t.events,["round","verify","round","verify"])
    def test_static_boundary(self):
        for name in ("host.mjs","card.mjs","appearance.mjs","card.css","assets/openai.svg"):
            data,mime=asset("/similarity/"+name)
            self.assertTrue(data);self.assertTrue(mime)
        for path in ("/similarity/../pilot.py","/similarity/%2e%2e", "/similarity/assets/../../worker.py",
                     "/similarity/worker.py","/similarity/assets/other.svg","/similarity/host.mjs?secret=x"):
            self.assertIsNone(asset(path))
    def test_no_escapes_or_arbitrary_operations(self):
        self.prep()
        for obj in ({"op":"shell","payload":{}},{"op":"round","payload":{"url":"elsewhere","count":3}},
                    {"op":"round","payload":{"count":True}},{"op":"verify","payload":{"round":"?"*32,"answers":["x"]}},
                    {"op":"verify","payload":{"round":"A"*32,"answers":["x"*12001]}}):
            self.assertEqual(self.b.request(obj),{"error":"input"})
        self.assertEqual(self.t.events,[])
    def test_corrupt_install_disables_service(self):
        self.prep()
        self.store.path(SIM_ID,"1.0.0").write_bytes(b"{}")
        self.assertEqual(self.send("round",count=3),{"error":"disabled"})
        self.assertIn("integrity",self.store.snapshot()["issues"])
    def test_local_cannot_override_first_party(self):
        path=self.store.local/SIM_ID;path.mkdir();(path/"module.json").write_bytes(RAW)
        self.assertIn("conflict",self.store.snapshot()["issues"])
        self.assertEqual(self.send("round",count=3),{"error":"disabled"})
    def test_disable_during_inflight_and_no_concurrency(self):
        self.prep();entered=threading.Event();finish=threading.Event()
        original=self.t.request
        def held(*args):entered.set();finish.wait(3);return original(*args)
        self.t.request=held
        seen=[];t=threading.Thread(target=lambda:seen.append(self.send("round",count=1)));t.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.send("round",count=1),{"error":"busy"})
            self.act("disable");self.b.reset()
        finally:finish.set();t.join(3)
        self.assertEqual(seen,[{"error":"disabled"}]);self.assertTrue(self.t.closed)
    def test_explicit_version_but_not_fabricated_or_downgrade(self):
        def act(op,target):
            return self.store.act({"op":op,"id":"demo.pulse","revision":self.store.snapshot()["revision"],"targetVersion":target})
        for bad in ("2.0.0",{},None):
            with self.assertRaises(ValueError):act("install",bad)
        m=next(x for x in act("install","1.1.0")["items"] if x["id"]=="demo.pulse")
        self.assertEqual(m["version"],"1.1.0")
        for op,target in (("update","1.0.0"),("update","1.1.0"),("rollback","1.0.0")):
            with self.assertRaises(ValueError):act(op,target)
    def test_scoped_catalog_provider(self):
        from core.registry import catalog
        calls=[]
        def source():
            calls.append(1);return {SIM_ID:catalog()[SIM_ID]}
        s=Registry(self.path,catalog_provider=source)
        self.assertEqual([m["id"] for m in s.snapshot()["items"]],[SIM_ID])
        s.act({"op":"install","id":SIM_ID,"revision":0})
        self.assertGreaterEqual(len(calls),3)
        self.assertTrue(s.snapshot()["items"][0]["installed"])
    def test_new_versions_and_rollback(self):
        from shutil import copyfile
        c=self.path/"catalog";c.mkdir()
        for f in ("model-similarity-1.0.0.zip","pulse-0.zip","pulse-1.zip","index.json"):copyfile(CAT/f,c/f)
        raw=json.dumps(dict(json.loads(RAW),version="1.1.0"),ensure_ascii=False).encode()
        blob=pack(raw);name="model-similarity-1.1.0.zip";(c/name).write_bytes(blob)
        idx=json.loads((c/"index.json").read_bytes());idx.append({"file":name,"id":SIM_ID,"size":len(blob),"sha256":digest(blob),"version":"1.1.0"})
        (c/"index.json").write_text(json.dumps(idx))
        with patch("core.registry.CAT",c):
            self.prep();up=self.act("update")
            self.assertTrue(any(x["id"]==SIM_ID and x["version"]=="1.1.0" and x["enabled"] for x in up["items"]))
            back=self.act("rollback")
            self.assertTrue(any(x["id"]==SIM_ID and x["version"]=="1.0.0" and x["enabled"] for x in back["items"]))
            rec=self.store.load()["modules"][SIM_ID]
            self.assertEqual(rec["version"],"1.0.0")
if __name__=="__main__":unittest.main(verbosity=2)
