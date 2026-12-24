"""Actual isolated native host routing; no external services or provider account."""
import http.client,json,secrets,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Surfaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-surfaces-")
        cls.root=Path(cls.tmp.name);cls.key=secrets.token_hex(32)
        cls.p=subprocess.Popen([sys.executable,"-I","-S","-B",str(ROOT/"pilot.py"),"--test",cls.root.name[8:],"--test-stdin"],
            cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        cls.p.stdin.write(cls.key+"\n");cls.p.stdin.flush()
        cls.origin=cls.p.stdout.readline().strip().rstrip("/")
        if not cls.origin.startswith("http://127.0.0.1:"):raise RuntimeError("private host did not start")
        cls.port=int(cls.origin.rsplit(":",1)[1])
    @classmethod
    def tearDownClass(cls):
        try:
            cls.p.stdin.close()
            if cls.p.wait(timeout=15)!=0:raise RuntimeError("host exit")
        finally:
            cls.p.stdout.close();cls.tmp.cleanup()
    def http(self,path,*,event=None,auth=True,origin=True):
        h={"Content-Type":"application/json","X-Hub":"pilot"}
        if auth:h["X-Hub-Launch"]=self.key
        if origin:h["Origin"]=self.origin
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=12)
        try:
            c.request("GET" if event is None else "POST",path,json.dumps(event) if event is not None else None,h)
            r=c.getresponse();return r.status,r.getheader("Content-Type"),r.read()
        finally:c.close()
    def j(self,path,event=None):
        status,mime,data=self.http(path,event=event)
        self.assertEqual(status,200);self.assertEqual(mime,"application/json")
        obj=json.loads(data);self.assertNotIn(self.key,str(obj));return obj
    def test_module_resources(self):
        for prefix,css in (("thermal","thermal.css"),("telegram-preview","telegram.css"),("workspace","workspace.css")):
            for file,mime in (("host.mjs","text/javascript"),(css,"text/css")):
                with self.subTest(prefix=prefix,file=file):
                    path="/"+prefix+"/"+file
                    status,kind,raw=self.http(path)
                    self.assertEqual(status,200);self.assertIn(mime,kind);self.assertGreater(len(raw),100)
                    self.assertEqual(self.http(path,auth=False)[0],403)
            self.assertEqual(self.http("/"+prefix+"/unknown.js")[0],404)
    def test_controllers_no_background_activation(self):
        mods=self.j("/module-catalog");self.assertEqual(mods["connection"],"disconnected")
        up=self.j("/engine-updates");self.assertEqual(up["policy"],"manual");self.assertEqual(up["status"],"not-checked")
        self.assertIsNone(up["candidate"]);self.assertIsNone(up["staged"])
        self.assertFalse((self.root/"runtime/engines/managed/running.json").exists())
        for path in ("/module-catalog","/engine-updates"):
            self.assertEqual(self.http(path,auth=False)[0],403)
            self.assertEqual(self.http(path,event={"op":"unused"},origin=False)[0],403)
            self.assertFalse(self.j(path,{"op":"unused"})["ok"])
    def test_home_catalog_is_minimal_and_does_not_connect(self):
        view=self.j("/engine",{"op":"overview"})
        self.assertFalse(view["connected"]);self.assertNotIn("current",view);self.assertNotIn("workspace",view)
        self.assertEqual(set(view["catalog"]),{"models","providers"})
        self.assertEqual(self.j("/engine",{"op":"readHomeDraft"}),{"text":""})
        self.assertFalse(self.j("/engine",{"op":"state"})["connected"])
    def test_no_unauthenticated_module_command(self):
        for route in ("/similarity","/action","/engine"):
            self.assertEqual(self.http(route,event={"op":"state"},auth=False)[0],403)
if __name__=="__main__":unittest.main(verbosity=2)
