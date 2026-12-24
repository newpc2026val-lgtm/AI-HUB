"""Offline Windows tests. All mutations use a disposable session in tests/."""
import http.client
import secrets
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from core.registry import CAT, Registry, digest, manifest, pack, unpack
from core.engine import CandidateEvidence, eligible


def sample(**kw):
    return json.dumps(dict(json.loads((CAT/"demo-1.json").read_bytes()), **kw)).encode()


def core_hashes():
    return {p: digest(p.read_bytes()) for p in (ROOT/"core").rglob("*") if p.is_file()}


class Pilot(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory(prefix="session-", dir=ROOT/"tests")
        self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name)
        self.before = core_hashes()
        self.store = Registry(self.root)

    def tearDown(self):
        self.assertEqual(self.before, core_hashes())

    @contextmanager
    def serve(self):
        cmd = [sys.executable,"-I","-B",str(ROOT/"pilot.py"),"--no-browser","--test",self.root.name[8:],"--test-stdin"]
        with subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True) as proc:
            try:
                self.launch=secrets.token_hex(32)
                proc.stdin.write(self.launch+"\n")
                proc.stdin.flush()
                self.url = proc.stdout.readline().strip().rstrip("/")
                self.assertTrue(self.url.startswith("http://127.0.0.1:"))
                self.port = int(self.url.rsplit(":",1)[1])
                yield
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)
                self.assertEqual(proc.returncode,0)

    def http(self, path, action=None, expected=200, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1",self.port,timeout=5)
        try:
            if action is None:
                conn.request("GET",path,headers={"X-Hub-Launch":self.launch})
            else:
                conn.request("POST",path,json.dumps(action),{"X-Hub-Launch":self.launch,"Content-Type":"application/json",
                             "X-Hub":"pilot","Origin":origin or self.url})
            res = conn.getresponse()
            self.assertEqual(res.status,expected)
            body = res.read()
            return json.loads(body) if path in ("/state","/action") else body
        finally:
            conn.close()

    def act(self, op, mid="demo.pulse", expected=200, **extras):
        rev = self.http("/state")["revision"]
        return self.http("/action",dict(id=mid,op=op,revision=rev,**extras),expected)

    def test_private_channel(self):
        with self.serve():
            prior=self.launch
            for path in ["/","/state","/ui.js","/engine","/action","/ready","/smoke"]:
                for extra in [{},{"X-Hub-Launch":"0"*64},{"X-Hub-Launch":self.launch,"Origin":"http://invalid.example"},
                              {"X-Hub-Launch":self.launch,"Sec-Fetch-Site":"cross-site"},
                              {"X-Hub-Launch":self.launch,"Host":"localhost"}]:
                    c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=4)
                    headers={"Origin":self.url,"Content-Type":"application/json","X-Hub":"pilot",**extra}
                    method="GET" if path in ("/","/state","/ui.js") else "POST"
                    c.request(method,path,b"{}",headers)
                    res=c.getresponse()
                    self.assertEqual(res.status,403)
                    self.assertNotIn(self.launch.encode(),res.read())
                    c.close()
            self.assertEqual(self.http("/state")["revision"],0)
            for path in ("/","/ui.js","/state"):
                self.assertNotIn(self.launch,str(self.http(path)))
        with self.serve():
            self.assertNotEqual(prior,self.launch)
            self.launch=prior
            self.http("/state",expected=403)

    def test_http_lifecycle_and_restart(self):
        with self.serve():
            self.assertIn(b"ui.js", self.http("/"))
            for path in ["/../pilot.py","/runtime/state.json","/modules/local/AGENTS.md","/core/schema.json","/%2e%2e/"]:
                self.http(path,expected=404)
            self.http("/action",{},403,"http://invalid.example")
            self.assertFalse(self.http("/state")["items"][0]["installed"])
            self.act("increment",expected=409)
            self.assertFalse(self.act("install")["items"][0]["enabled"])
            self.act("enable")
            self.act("order",mid="",order=["modules","demo.pulse","home","chat"])
            self.act("increment")
            self.assertEqual(self.act("update")["items"][0]["version"],"1.1.0")
            self.http("/action",dict(id="demo.pulse",op="increment",revision=0),409)
        with self.serve():
            state = self.http("/state")
            self.assertEqual(state["order"],["modules","demo.pulse","home","chat"])
            self.assertEqual(state["items"][0]["value"],1)
            m = self.act("rollback")["items"][0]
            self.assertEqual((m["version"],m["value"]),("1.0.0",1))
            self.assertFalse(self.act("disable")["items"][0]["enabled"])
            self.act("increment",expected=409)
            self.assertEqual(self.act("enable")["items"][0]["value"],1)
            self.act("install","../core",409)
            self.act("shell",expected=409)

    def test_local_module_conflict_and_edit(self):
        a = self.store.local/"local.tasks"
        a.mkdir()
        raw = sample(id=a.name, attachTo="demo.pulse")
        (a/"module.json").write_bytes(raw)
        clash = self.store.local/"demo.pulse"
        clash.mkdir()
        (clash/"module.json").write_bytes(sample())
        with self.serve():
            self.assertIn("conflict",self.http("/state")["issues"])
            self.act("enable",a.name,pin=digest(raw))
            self.act("increment",a.name)
            self.act("install")
            self.act("update")
            self.assertEqual((a/"module.json").read_bytes(),raw)
            self.assertEqual((clash/"module.json").read_bytes(),sample())
            (a/"module.json").write_bytes(sample(id=a.name,version="2.0.0"))
            self.act("increment",a.name,409)
            self.act("enable",a.name,409,pin=digest(raw))
            (a/"extra.js").write_text("throw Error()")
            self.assertIn("local",self.http("/state")["issues"])

    def test_fail_before_commit_and_tamper(self):
        self.store.act(dict(op="install",revision=0,id="demo.pulse"))
        self.store.act(dict(op="enable",revision=1,id="demo.pulse"))
        from core.registry import atomic
        def fault(path,data):
            if path == self.store.state:
                raise OSError("interrupted before commit")
            atomic(path,data)
        with patch("core.registry.atomic",side_effect=fault), self.assertRaises(OSError):
            self.store.act(dict(op="update",revision=2,id="demo.pulse"))
        self.assertEqual(Registry(self.root).snapshot()["items"][0]["version"],"1.0.0")
        self.store.act(dict(op="update",revision=2,id="demo.pulse"))
        self.store.path("demo.pulse","1.1.0").write_bytes(sample())
        state = self.store.snapshot()
        self.assertIn("integrity",state["issues"])
        self.assertFalse(state["items"][0]["enabled"])
        self.assertTrue(self.store.act(dict(op="rollback",revision=3,id="demo.pulse"))["items"][0]["enabled"])

    def test_manifest(self):
        for bad in [dict(id="core.nav"),dict(id="con.name"),dict(id="../a"),dict(hubApi="2.0"),
                    dict(attachTo="demo.pulse"),dict(code="alert(1)"),dict(permissions=["network"]),dict(dependencies=["loop"]),
                    dict(contributes=["sidebar.items@1","navigation.routes@1","theme.override"]),
                    dict(version="1.0.0:stream"),dict(name={"uk":"<script>","en":"Hi"})]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                manifest(sample(**bad))
        with self.assertRaises(ValueError):
            manifest(b'{"id":"a.a",'+sample()[1:])

    def test_contract_edges(self):
        original = json.loads(sample())
        for key,value in [("manifestVersion",True),("permissions",["module.storage","module.storage"]),
                ("view",dict(original["view"],icon="script")),("name",{"uk":"A","en":"x"*141}),
                ("summary",{"uk":"A","en":"B","html":"x"}),
                ("command",dict(original["command"],step=True)),("command",dict(original["command"],step=11)),
                ("contributes",["sidebar.items@1","navigation.routes@1","sidebar.items@1"]),
                ("contributes",["home.cards@1"])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                manifest(sample(**{key:value}))
        self.assertEqual(manifest(sample()), original)

    def test_archive(self):
        raw = sample()
        blob = pack(raw)
        self.assertEqual(unpack(blob,digest(blob)),raw)
        with self.assertRaises(ValueError):
            unpack(blob,"0"*64)
        for name,mode,extra in [("../core/ui.js",0,False),("C:/x",0,False),("module.json:ads",0,False),
                ("..\\evil",0,False),("module.json",0o120777 << 16,False),("module.json",1024,False),
                ("module.json",0,True),("module.json",0,False)]:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf,"w") as z:
                info = zipfile.ZipInfo(name)
                info.external_attr = mode
                z.writestr(info,raw if mode or extra or name!="module.json" else b"!"*20000)
                if extra:
                    z.writestr("extra.exe",b"never executed")
            data = buf.getvalue()
            with self.assertRaises(ValueError):
                unpack(data,digest(data))

    def test_engine_policy_mock(self):
        from dataclasses import replace
        ok = CandidateEvidence("2.0.0","1.0",True,True,True,True)
        self.assertTrue(eligible(ok,0))
        self.assertFalse(eligible(ok,1))
        self.assertFalse(eligible(replace(ok,adapter_api="2.0"),0))
        for field in ["integrity_verified","source_verified","isolated_smoke_passed","sessions_backed_up"]:
            self.assertFalse(eligible(replace(ok,**{field:False}),0))


if __name__ == "__main__":
    unittest.main(verbosity=2)

