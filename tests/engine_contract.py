"""End-to-end loopback contract tests. No real engine or accounts."""
from pathlib import Path
import json
import os
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from core.chat import Bridge
from core.engine import EngineAdapter,ADAPTER_API
from core.opencode import OpenCode, EngineError, VERSION

MODEL={"id":"echo-test","providerID":"synthetic"}


class EngineTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-engine-")
        self.addCleanup(directory.cleanup)
        self.b=Bridge(Path(directory.name))
        self.addCleanup(self.b.close)
        self.req("connect",engine="synthetic")
        self.b.backend.delay=.055
        self.sid=self.req("create",model=MODEL,title="Synthetic")["selected"]

    def req(self,op,**kw):
        return self.b.request(dict(op=op,sid=getattr(self,"sid",None),**kw))

    def wait(self,fn,limit=4):
        start=time.monotonic()
        while time.monotonic()-start<limit:
            value=self.req("state")["current"]
            if fn(value):
                return value
            time.sleep(.02)
        self.fail("Missing expected state. Trace "+str(list(self.b.trace)))

    def status(self,name):
        return self.wait(lambda x:x["status"]==name)

    def test_identity_catalog_and_crud(self):
        self.assertIsInstance(self.b.client,EngineAdapter)
        self.assertEqual(self.b.client.api,ADAPTER_API)
        peer=self.b.backend
        for password,pid in [("x"*48,os.getpid()),(peer.password,os.getpid()+1)]:
            with self.assertRaises(EngineError):
                OpenCode(peer.port,password,pid,peer.directory).handshake()
        data=self.req("list")
        self.assertNotIn(peer.password,json.dumps(data))
        self.assertEqual(data["contract"],VERSION)
        self.assertEqual(len(data["catalog"]["models"]),2)
        with self.assertRaises(EngineError):
            self.req("create",title="bad",model=dict(MODEL,id="other"))
        self.req("rename",title="Renamed")
        self.assertEqual(self.req("list")["sessions"][0]["title"],"Renamed")
        self.assertEqual(self.req("select")["current"]["id"],self.sid)
        self.assertIsNone(self.req("delete")["current"])
        self.assertFalse(self.b.client.sessions()["data"])

    def test_ack_sse(self):
        current=self.req("prompt",text="Hello")["current"]
        self.assertEqual([x["type"] for x in current["messages"]],["user"])
        self.assertTrue(current["ack"].startswith("msg_"))
        self.status("streaming")
        end=self.status("succeeded")
        self.assertEqual(end["messages"][-1]["text"],"Synthetic · Hello")
        trace=list(self.b.trace)
        self.assertLess(trace.index("ack"),trace.index("delta"))
        self.assertEqual(trace.count("delta"),3)
        self.assertEqual(trace[-1],"succeeded")

    def test_reconnect_no_replay(self):
        self.req("prompt",text="/reconnect")
        end=self.wait(lambda x:x["status"]=="succeeded" and self.b.reconnects>=1)
        self.assertEqual(len(end["messages"]),2)
        self.assertEqual(end["messages"][-1]["text"],"Synthetic · /reconnect")
        self.assertEqual(self.b.backend.submissions,1)

    def test_permission_disconnect_and_explicit_reply(self):
        for choice in ("once","reject"):
            self.req("prompt",text="/permission")
            p=self.status("permission")["pending"][0]
            n=self.b.reconnects
            self.b.backend.drop()
            self.wait(lambda x:self.b.reconnects>n and x["pending"])
            for rid,decision in [(p["id"],"always"),("unknown",choice)]:
                with self.assertRaises(EngineError):
                    self.req("reply",rid=rid,decision=decision)
            self.assertEqual(self.b.backend.decisions,[] if choice=="once" else ["once"])
            self.req("reply",rid=p["id"],decision=choice)
            self.status("succeeded")
            with self.assertRaises(EngineError):
                self.req("reply",rid=p["id"],decision=choice)
        self.assertEqual(self.b.backend.decisions,["once","reject"])

    def test_interrupt_and_queue(self):
        self.req("prompt",text="/slow")
        self.status("running")
        q=self.req("prompt",text="second")["current"]["queue"]
        self.assertEqual(len(q),1)
        with self.assertRaises(EngineError):
            self.req("cancel",mid="other")
        current=self.req("cancel",mid=q[0]["id"])["current"]
        self.assertTrue(current["active"])
        self.assertFalse(current["queue"])
        self.req("interrupt")
        self.assertFalse(self.status("interrupted")["active"])

    def test_failure_and_timeout_after_accept(self):
        self.req("prompt",text="/fail")
        self.status("failed")
        with self.assertRaisesRegex(EngineError,"timeout"):
            self.req("prompt",text="/timeout")
        self.status("succeeded")
        self.assertEqual(self.b.backend.submissions,2)
        self.assertIn("uncertain",self.b.trace)

    def test_no_cross_session(self):
        self.req("prompt",text="/slow")
        other=self.req("create",title="Other",model=dict(MODEL,id="length-test"))["selected"]
        self.assertFalse(self.req("state")["current"]["messages"])
        self.b.request(dict(op="prompt",text="abc",sid=other))
        self.assertEqual(self.status("succeeded")["messages"][-1]["text"],"Synthetic · 3")
        original=self.req("select")["current"]
        self.assertEqual(len(original["messages"]),1)
        self.req("interrupt")


if __name__=="__main__":
    unittest.main(verbosity=2)

