"""Native GitHub credential boundary. No real token, Qt window, network or account."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"_system/hub"))
from hub_module_auth import ModuleCredential
from module_catalog_remote import ModuleCatalog,REF,REPO
# Build clearly fake values at runtime, never a user token.
def fake(i="X"):return "".join(("git","hub","_pat_",i*36))
class Native(unittest.TestCase):
    def setUp(self):
        self.session=ModuleCredential()
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="_native-catalog-test-");self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.calls=[]
        self.commit="a"*40
        def transport(path,*,credential,limit,accept):
            self.calls.append((path,bool(credential),credential==fake()))
            if path==REF:return json.dumps({"ref":"refs/heads/main","object":{"type":"commit","sha":self.commit}}).encode()
            return b'{"schema":1,"modules":[]}'
        self.catalog=ModuleCatalog(self.root,credential_provider=self.session.credential,
                                   connection_ready=self.session.connected,transport=transport)
    def connect(self):return self.session.connect_from_native(lambda:(True,fake()))
    def refresh(self):return self.catalog.action({"op":"refresh","revision":self.catalog.status()["revision"]})
    def test01_disconnected_status_no_secret_or_credential_read(self):
        self.assertFalse(self.session.connected())
        self.assertEqual(self.catalog.status()["connection"],"disconnected")
        self.assertIsNone(self.session.credential())
        self.assertFalse(self.calls)
    def test02_connect_native_only_does_not_send_network(self):
        self.assertTrue(self.connect())
        self.assertTrue(self.session.connected());self.assertEqual(self.catalog.status()["connection"],"native")
        self.assertFalse(self.calls);self.assertNotIn(fake(),repr(self.session));self.assertNotIn(fake(),json.dumps(self.catalog.status()))
        self.assertEqual(list(self.root.iterdir()),[])
    def test03_only_explicit_refresh_uses_current_session_secret(self):
        self.assertTrue(self.connect())
        self.assertTrue(self.refresh()["ok"]);self.assertEqual(len(self.calls),2)
        self.assertTrue(all(x[1] and x[2] for x in self.calls))
        for p in self.root.rglob("*"):
            if p.is_file():self.assertNotIn(fake().encode(),p.read_bytes())
    def test04_disconnect_erases_and_no_future_native_call(self):
        self.connect();self.refresh();self.session.disconnect()
        self.assertFalse(self.session.connected());self.assertIsNone(self.session.credential())
        calls=len(self.calls)
        self.assertEqual(self.refresh()["error"],"github-connection-needed")
        self.assertEqual(len(self.calls),calls)
    def test05_native_cancel_and_invalid_values_never_connect(self):
        for answer in ((False,fake()),(True,"bad"),(True,"ghp_"+"X"*36),
                       (True,fake()+"\r\nX-Test: injected"),(True," "+fake()),(1,fake())):
            self.assertFalse(self.session.connect_from_native(lambda:answer))
            self.assertFalse(self.session.connected());self.assertFalse(self.session.pending())
    def test06_prompt_error_does_not_propagate_or_log_input(self):
        def fail():raise RuntimeError(fake())
        self.assertFalse(self.session.connect_from_native(fail))
        self.assertFalse(self.session.pending());self.assertFalse(self.session.connected())
    def test07_concurrent_native_prompt_limited_and_disconnect_blocks_completion(self):
        ready=threading.Event();release=threading.Event();result=[]
        def ask():ready.set();release.wait(4);return True,fake()
        thread=threading.Thread(target=lambda:result.append(self.session.connect_from_native(ask)))
        thread.start()
        try:
            self.assertTrue(ready.wait(4));self.assertTrue(self.session.pending());self.assertFalse(self.connect())
            self.session.disconnect()
        finally:release.set();thread.join(4)
        self.assertEqual(result,[False]);self.assertFalse(self.session.connected())
    def test08_disconnect_mid_refresh_prevents_remaining_request(self):
        self.connect();old=self.catalog.transport
        def changed(*args,**kw):
            response=old(*args,**kw);self.session.disconnect();return response
        self.catalog.transport=changed
        self.assertEqual(self.refresh()["error"],"github-connection-needed")
        self.assertEqual(len(self.calls),1);self.assertIsNone(self.catalog.status()["commit"])
    def test09_reconnect_mid_refresh_cannot_complete_using_revoked_copy(self):
        self.connect();old=self.catalog.transport
        def changed(*args,**kw):
            response=old(*args,**kw)
            self.session.disconnect();self.session.connect_from_native(lambda:(True,fake("Z")))
            return response
        self.catalog.transport=changed
        self.assertEqual(self.refresh()["error"],"github-connection-needed");self.assertEqual(len(self.calls),1)
    def test10_renderer_cannot_supply_token_in_action_body(self):
        s=self.catalog.action({"op":"refresh","revision":0,"credential":fake()})
        self.assertEqual(s["error"],"invalid-request");self.assertFalse(self.session.connected());self.assertFalse(self.calls)
    def test11_new_process_state_has_no_native_credential(self):
        self.connect();self.refresh();fresh=ModuleCredential()
        c=ModuleCatalog(self.root,credential_provider=fresh.credential,connection_ready=fresh.connected)
        self.assertEqual(c.status()["connection"],"disconnected")
        self.assertEqual(c.status()["commit"],self.commit)

if __name__=="__main__":unittest.main(verbosity=2)
