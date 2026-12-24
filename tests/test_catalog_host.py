"""Native /module-catalog contract. All private/public paths use a fixture transport; no network or real accounts."""
from pathlib import Path
import dataclasses
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import catalog_remote as rc, catalog_host as host, registry

class MockTransport:
    def __init__(self):
        self.commit="1"*40; self.history={}; self.requests=[]; self.failure=None
        self.add(self.commit)
    def add(self,commit):
        raw=(ROOT/"catalog"/"pulse-0.zip").read_bytes()
        idx=json.loads((ROOT/"catalog"/"index.json").read_text(encoding="utf8"))[:1]
        self.history[commit]={"index.json":json.dumps(idx).encode(),"pulse-0.zip":raw,"demo-1.json":(ROOT/"catalog"/"demo-1.json").read_bytes()}
    def __call__(self,path,*,credential,accept,limit):
        self.requests.append((path,credential is not None))
        if self.failure: raise rc.CatalogError(self.failure)
        if path==rc.REF:
            return json.dumps({"ref":"refs/heads/main","object":{"type":"commit","sha":self.commit}}).encode()
        name,sha=path.split("?ref=");return self.history[sha][name.rsplit("/",1)[-1]]

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="hub-catalog-route-",dir=ROOT/"tests")
        self.addCleanup(self.temp.cleanup); self.app=Path(self.temp.name)
        self.transport=MockTransport(); self.reads=0; self.connected=True
        def explicit_fixture_source():
            self.reads+=1
            return "fixture-only"
        self.host=host.CatalogHost(self.app,client=rc.RemoteCatalog(transport=self.transport),
                          credential_supplier=explicit_fixture_source,connection_ready=lambda:self.connected)
    def action(self,op,**kw):
        return self.host.action({"op":op,"revision":self.host.status()["revision"],**kw})
    def download(self):return self.action("download",id="demo.pulse",version="1.0.0")
    def test01_get_is_offline_and_never_reads_native_secret(self):
        s=self.host.status()
        self.assertEqual((s["ok"],s["connection"],s["privateRepo"],s["entries"],s["retained"]),
                         (True,"native",True,[],0))
        self.assertEqual(self.reads,0);self.assertFalse(self.transport.requests)
        self.assertFalse((self.app/"runtime").exists())
    def test02_missing_native_connection_never_attempts_private_request(self):
        self.connected=False; result=self.action("refresh")
        self.assertEqual((result["ok"],result["error"],result["connection"],result["revision"]),
                         (False,"github-connection-needed","disconnected",0))
        self.assertFalse(self.transport.requests);self.assertEqual(self.reads,0)
    def test03_explicit_check_only_discovers_pins_without_install(self):
        s=self.action("refresh")
        self.assertTrue(s["ok"]);self.assertEqual(s["commit"],self.transport.commit)
        self.assertEqual(s["entries"],[{"id":"demo.pulse","version":"1.0.0","cached":False}])
        self.assertEqual(s["retained"],0);self.assertEqual(self.reads,1)
        self.assertEqual(len(self.transport.requests),2);self.assertFalse((self.app/"modules").exists())
    def test04_prepare_then_offline_fetch_without_secret(self):
        self.action("refresh");s=self.download()
        self.assertTrue(s["ok"]);self.assertTrue(s["entries"][0]["cached"])
        self.assertEqual(s["retained"],1);self.assertEqual(len(self.transport.requests),3)
        self.connected=False; self.transport.failure="connection-unavailable"
        out=self.download();self.assertTrue(out["ok"]);self.assertEqual(out["connection"],"disconnected")
        self.assertEqual((self.reads,len(self.transport.requests)),(2,3))
        self.assertFalse((self.app/"modules").exists())
    def test05_cached_state_survives_network_failure(self):
        self.action("refresh");s=self.download();self.transport.failure="connection-unavailable"
        bad=self.action("refresh")
        self.assertEqual((bad["ok"],bad["error"],bad["commit"],bad["retained"],bad["revision"]),
                         (False,"network-unavailable",s["commit"],1,s["revision"]))
    def test06_no_bearer_or_endpoint_from_renderer(self):
        for args in ({"op":"refresh","revision":0,"credential":"fixture-only"},
                     {"op":"refresh","revision":0,"url":"https://example.invalid"},
                     {"op":"download","revision":0,"id":"demo.pulse","version":"1.0.0","hash":"1"*64},
                     {"op":"download","revision":0,"id":"../private","version":"1.0.0"},
                     {"op":"download","revision":0,"id":"demo.pulse","version":"latest"}):
            with self.subTest(op=args["op"]):
                self.assertEqual(self.host.action(args)["error"],"invalid-request")
        self.assertEqual(self.reads,0);self.assertFalse(self.transport.requests)
    def test07_malformed_actions_stay_offline(self):
        for value in (None,[],{},{"op":"refresh","revision":True},{"op":"refresh","revision":-1},{"op":"refresh-all","revision":0}):
            self.assertEqual(self.host.action(value)["error"],"invalid-request")
        self.assertFalse(self.transport.requests);self.assertEqual(self.reads,0)
    def test08_stale_click_before_credentials(self):
        self.action("refresh")
        bad=self.host.action({"op":"refresh","revision":0})
        self.assertEqual(bad["error"],"stale-cache-revision");self.assertEqual(self.reads,1)
    def test09_missing_package_does_not_prompt_or_read_secret(self):
        bad=self.download()
        self.assertEqual(bad["error"],"package-not-in-snapshot")
        self.action("refresh")
        bad=self.action("download",id="unknown.sample",version="9.0.0")
        self.assertEqual(bad["error"],"package-not-in-snapshot");self.assertEqual(self.reads,1)
    def test10_native_failure_is_sanitized(self):
        def failed():raise RuntimeError("fixture-only")
        self.host._credential_supplier=failed
        s=self.action("refresh");self.assertEqual(s["error"],"github-connection-needed")
        self.assertNotIn("fixture-only",json.dumps(s));self.assertFalse(self.transport.requests)
    def test11_no_credential_in_state_or_response(self):
        self.action("refresh");s=self.download()
        self.assertNotIn("fixture-only",json.dumps(s))
        for f in self.app.rglob("*"):
            if f.is_file():self.assertNotIn(b"fixture-only",f.read_bytes())
    def test12_rollback_indexes_preserve_retained_count_without_network(self):
        self.action("refresh");s=self.download()
        self.transport.commit="2"*40;self.transport.add(self.transport.commit)
        newer=self.action("refresh");self.assertTrue(newer["canRollbackCatalog"])
        seen=len(self.transport.requests); reads=self.reads
        self.connected=False
        older=self.action("rollbackCatalog")
        self.assertEqual(older["commit"],s["commit"]);self.assertEqual(older["retained"],1)
        self.assertEqual((len(self.transport.requests),self.reads),(seen,reads))
    def test13_public_catalog_needs_no_credentials(self):
        x=host.CatalogHost(self.app,client=rc.RemoteCatalog(transport=self.transport),private=False)
        r=x.action({"op":"refresh","revision":0})
        self.assertTrue(r["ok"]);self.assertFalse(r["privateRepo"])
        self.assertTrue(all(not has for _,has in self.transport.requests))
    def test14_authenticated_route_can_install_through_real_registry_callback(self):
        self.action("refresh");self.download()
        reg=registry.Registry(self.app,catalog_provider=self.host.registry_source)
        before=reg.snapshot()
        result=reg.act({"op":"install","id":"demo.pulse","targetVersion":"1.0.0","revision":before["revision"]})
        current=next(r for r in result["items"] if r["id"]=="demo.pulse")
        self.assertTrue(current["valid"]);self.assertTrue(current["installed"]);self.assertFalse(current["enabled"])
        self.assertEqual(len(self.transport.requests),3)
    def test15_explicit_concurrent_click_returns_busy(self):
        self.host._lock.acquire()
        try:
            self.assertEqual(self.action("refresh")["error"],"catalog-busy")
        finally:self.host._lock.release()
        self.assertFalse(self.transport.requests)
    def test16_unknown_remote_failure_never_echoes_private_response(self):
        self.transport.failure="unexpected-fixture-contents"
        r=self.action("refresh")
        self.assertEqual(r["error"],"catalog-unavailable")
        self.assertNotIn("unexpected-fixture",json.dumps(r))
    def test17_default_disconnected_safe_with_no_secure_ui(self):
        h=host.CatalogHost(self.app)
        self.assertEqual(h.status()["connection"],"disconnected")
        with patch("http.client.HTTPSConnection") as unused:
            self.assertEqual(h.action({"op":"refresh","revision":0})["error"],"github-connection-needed")
            unused.assert_not_called()


class RealRoute(unittest.TestCase):
    def test18_hub_process_uses_retained_private_module_offline(self):
        import secrets, subprocess
        from http.client import HTTPConnection
        with tempfile.TemporaryDirectory(prefix="session-",dir=ROOT/"tests") as tmp:
            app=Path(tmp); test_name=app.name[8:]
            data=json.loads((ROOT/"catalog"/"demo-1.json").read_text(encoding="utf8"))
            data.update(id="sample.retained")
            raw=json.dumps(data).encode(); archive=registry.pack(raw)
            row={"id":"sample.retained","file":"sample.retained-1.0.0.zip","version":"1.0.0",
                 "size":len(archive),"sha256":hashlib.sha256(archive).hexdigest()}
            transport=MockTransport()
            transport.history[transport.commit]={"index.json":json.dumps([row]).encode(),row["file"]:archive,"sample.retained-1.0.0.json":raw}
            seed=host.CatalogHost(app,client=rc.RemoteCatalog(transport=transport),private=False)
            self.assertTrue(seed.action({"op":"refresh","revision":0})["ok"])
            self.assertTrue(seed.action({"op":"download","revision":1,"id":"sample.retained","version":"1.0.0"})["ok"])
            cmd=[sys.executable,"-I","-S","-B",str(ROOT/"pilot.py"),"--no-browser","--test",test_name,"--test-stdin"]
            with subprocess.Popen(cmd,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as p:
                try:
                    key=secrets.token_hex(32)
                    p.stdin.write((key+"\n").encode());p.stdin.flush()
                    url=p.stdout.readline(256).decode().strip().rstrip("/")
                    self.assertTrue(url.startswith("http://127.0.0.1:"))
                    port=int(url.rsplit(":",1)[1])
                    def http(path,body=None,*,valid=True):
                        h={"X-Hub-Launch":key if valid else "invalid","X-Hub":"pilot","Content-Type":"application/json","Origin":url}
                        conn=HTTPConnection("127.0.0.1",port,timeout=4)
                        try:
                            conn.request("GET" if body is None else "POST",path,None if body is None else json.dumps(body).encode(),h)
                            res=conn.getresponse();return res.status,json.loads(res.read(32000))
                        finally:conn.close()
                    self.assertEqual(http("/module-catalog",valid=False)[0],403)
                    code,st=http("/module-catalog")
                    self.assertEqual((code,st["ok"],st["connection"],st["retained"]),(200,True,"disconnected",1))
                    code,blocked=http("/module-catalog",{"op":"refresh","revision":st["revision"]})
                    self.assertEqual((code,blocked["error"]),(200,"github-connection-needed"))
                    code,kept=http("/module-catalog",{"op":"download","revision":st["revision"],"id":"sample.retained","version":"1.0.0"})
                    self.assertEqual((code,kept["ok"]),(200,True))
                    state=http("/state")[1]
                    self.assertIn("sample.retained",{m["id"] for m in state["items"]})
                    code,out=http("/action",{"op":"install","id":"sample.retained","targetVersion":"1.0.0","revision":state["revision"]})
                    self.assertEqual(code,200)
                    mod=next(m for m in out["items"] if m["id"]=="sample.retained")
                    self.assertTrue(mod["installed"] and mod["valid"]);self.assertFalse(mod["enabled"])
                    self.assertFalse((app/"runtime"/"engines").exists())
                finally:
                    p.stdin.close();p.wait(timeout=12)
                self.assertEqual(p.returncode,0)


if __name__=="__main__":
    unittest.main(verbosity=2)
