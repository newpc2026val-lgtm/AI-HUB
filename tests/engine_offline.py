"""Public Hub HTTP contract, no live model/account. --signed opts into verified local OpenCode."""
from contextlib import contextmanager
import http.client
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from core.chat import Bridge
from core.opencode import EngineError
SIGN="--signed" in sys.argv
if SIGN:
    sys.argv.remove("--signed")


class Discovery(unittest.TestCase):
    @contextmanager
    def host(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-inspect-") as temp:
            folder=Path(temp)
            self.profile=folder
            key=secrets.token_hex(32)
            cmd=[sys.executable,"-I","-S","-B",str(ROOT/"pilot.py"),"--test",folder.name[8:],"--test-stdin"]
            with subprocess.Popen(cmd,cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
                try:
                    proc.stdin.write(key+"\n")
                    proc.stdin.flush()
                    origin=proc.stdout.readline().strip().rstrip("/")
                    self.assertTrue(origin.startswith("http://127.0.0.1:"))
                    port=int(origin.split(":")[-1])
                    def req(op,code=200,**kw):
                        conn=http.client.HTTPConnection("127.0.0.1",port,timeout=95)
                        try:
                            conn.request("POST","/engine",json.dumps(dict(op=op,**kw)),{
                                "Origin":origin,"X-Hub":"pilot","X-Hub-Launch":key,"Content-Type":"application/json"})
                            res=conn.getresponse()
                            data=json.loads(res.read())
                            self.assertEqual(res.status,code,str(data.get("error")))
                            self.assertNotIn(key,str(data))
                            return data
                        finally:
                            conn.close()
                    yield req
                finally:
                    proc.stdin.close()
                    self.assertEqual(proc.wait(timeout=20),0)

    def test_catalog_switching_and_redaction(self):
        with self.host() as req:
            before=req("state")
            self.assertFalse(before["capabilities"]["canPrompt"])
            req("connect",409,engine="http://not-an-engine.invalid")
            for _ in range(2):
                data=req("connect",engine="synthetic")
                self.assertTrue(data["capabilities"]["canPrompt"])
                self.assertEqual(data["discovery"]["state"],"ready")
                catalog=data["catalog"]
                self.assertEqual(catalog["agents"][0]["id"],"fixture-build")
                self.assertEqual(catalog["skills"][0]["id"],"fixture-check")
                self.assertNotIn("INTERNAL-FIXTURE",json.dumps(data))
                self.assertEqual(req("discover")["catalog"],catalog)
                after=req("disconnect")
                self.assertEqual(after["status"],"disconnected")
                self.assertEqual(after["catalog"]["agents"],[])

    def test_no_offline_backend_fallback(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-fail-") as tmp:
            b=Bridge(Path(tmp))
            with patch("core.chat.SignedOfflineRuntime",side_effect=EngineError("publisher")), self.assertRaisesRegex(EngineError,"publisher"):
                b.request(dict(op="connect",engine="opencode-offline"))
            self.assertFalse(b.snapshot()["connected"])
            self.assertIsNone(b.backend)
            self.assertFalse(b.snapshot()["capabilities"]["canPrompt"])
            b.close()

    def test_partial_discovery_preserves_other_sections(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-partial-") as tmp:
            b=Bridge(Path(tmp))
            try:
                b.request(dict(op="connect",engine="synthetic"))
                original=b.client.call
                def call(method,path,payload=None):
                    if path.startswith("/agent?"):
                        raise EngineError("http-503")
                    return original(method,path,payload)
                with patch.object(b.client,"call",side_effect=call):
                    data=b.request(dict(op="discover"))
                self.assertTrue(data["connected"])
                self.assertEqual(data["discovery"]["errors"],{"agents":"http-503"})
                self.assertEqual(data["discovery"]["state"],"partial")
                self.assertEqual(len(data["catalog"]["models"]),2)
            finally:
                b.close()

    @unittest.skipUnless(SIGN,"pass --signed for the locally pinned Windows engine")
    def test_official_signed_via_hub_route(self):
        with self.host() as req:
            self.assertEqual(req("state")["discovery"]["state"],"disconnected")
            data=req("connect",engine="opencode-offline")
            self.assertEqual(data["engine"],"opencode-offline")
            self.assertTrue(data["connected"])
            self.assertFalse(data["capabilities"]["canPrompt"])
            self.assertFalse(data["capabilities"]["canCreate"])
            self.assertEqual(data["discovery"]["sessionCount"],0)
            self.assertNotIn(str(self.profile),str(data))
            self.assertTrue(data["catalog"]["agents"],str(data["discovery"]["errors"]))
            for op in ("create","prompt","rename","delete","cancel","reply","interrupt"):
                self.assertEqual(req(op,409,sid="test")["error"],"inspection-only")
            new=req("discover")
            self.assertEqual(data["catalog"]["agents"],new["catalog"]["agents"])
            counts={k:len(v) for k,v in data["catalog"].items()}
            print("SIGNED Hub route: catalog counts",counts,"sections with errors",data["discovery"]["errors"],flush=True)
            print("Signed agent IDs:",",".join(str(a.get("id")) for a in data["catalog"]["agents"][:12]),flush=True)
            self.assertFalse(data["discovery"]["errors"],data["discovery"]["errors"])
            self.assertEqual(data["discovery"]["state"],"not-configured")
            done=req("disconnect")
            self.assertFalse(done["connected"])
            self.assertEqual(list((self.profile/"runtime/engines/inspection").iterdir()),[])
            self.assertEqual(req("connect",engine="synthetic")["engine"],"synthetic")

if __name__=="__main__":
    unittest.main(verbosity=2)
