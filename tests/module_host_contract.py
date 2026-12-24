"""Integrated Rebuilt 7.5 module host tests. No real provider, account, network or hardware."""
from pathlib import Path
import ast
import os
import shutil
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
SOURCES=ROOT/"_system/hub"
sys.path.insert(0,str(SOURCES))
PORT=52154
BASE=f"http://127.0.0.1:{PORT}"
NATIVE={"hub.temperatures","hub.telegram","hub.mistralember","hub.skyline"}
IDS=NATIVE|{"hub.model-similarity"}


class ModuleHost(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="module-qa-",dir=ROOT/"tests")
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.home=self.root/"synthetic-home";self.home.mkdir()
        self.data=self.root/"_system";self.data.mkdir()
        shutil.copytree(ROOT/"_system/modules",self.data/"modules")
        # All profiles are created solely under this new test root.
        env={k:str(self.home) for k in ("HOME","USERPROFILE","APPDATA","LOCALAPPDATA")}
        self.env=patch.dict(os.environ,env);self.env.start();self.addCleanup(self.env.stop)
        def deny(*a,**kw):raise AssertionError("External network disabled in module acceptance test")
        original=socket.socket.connect
        def loopback_only(sock,address):
            # Windows asyncio initializes its local self-pipe using socketpair.
            # Block any non-loopback destination; high-level HTTP stays blocked.
            assert isinstance(address,tuple) and address[0] in ("127.0.0.1","::1"),"External destination"
            return original(sock,address)
        for target,replacement in (("socket.create_connection",deny),("socket.socket.connect",loopback_only),
                                   ("urllib.request.urlopen",deny),("requests.sessions.Session.request",deny)):
            m=patch(target,replacement);m.start();self.addCleanup(m.stop)
        from hub_core import Hub
        from hub_api import create_app, module_enabled
        from fastapi.testclient import TestClient
        self.enabled=module_enabled
        self.hub=Hub(str(self.root),profile="modules-fixture",port=PORT)
        self.addCleanup(self.hub.shutdown)
        self.hub.room_public_disabled=True
        self.app=create_app(self.hub)
        self.key=self.hub.config.get("access_key")
        assert self.key and len(self.key)>10
        self.client=TestClient(self.app,base_url=BASE,client=("127.0.0.1",40123))
        self.addCleanup(self.client.close)
        self.h={"X-Hub-Key":self.key,"Origin":BASE}
    def get(self,path="/api/modules",**kw):
        return self.client.get(path,headers={**self.h,**kw})
    def state(self):
        r=self.get();self.assertEqual(r.status_code,200,r.text);return r.json()
    def act(self,op,mid):
        r=self.client.post("/api/modules",headers=self.h,json={"op":op,"id":mid,"revision":self.state()["revision"]})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def test_existing_defaults_and_core_api(self):
        s=self.state();self.assertEqual({r["id"] for r in s["modules"]},IDS)
        self.assertTrue(all(r["enabled"] and r["effectiveEnabled"] and r["installed"] for r in s["modules"]))
        self.assertFalse(s["restartRequired"]);self.assertEqual(s["revision"],0)
        self.assertFalse((self.root/"_system/data/modules/profile-modules-fixture/.modules-state.json").exists())
        self.assertEqual(self.client.get("/api/ping").status_code,200)
        self.assertEqual(self.client.get("/api/chats").status_code,401)
        self.assertEqual(self.get("/api/chats").status_code,200)
        routes={r.path for r in self.app.routes}
        self.assertIn("/api/wb/overview",routes) # Registration only, not personal WorkBuddy reads.
        self.assertIn("/api/v5/dubias/{operation}",routes)
    def test_owner_local_only(self):
        api="/api/modules"
        for headers in ({},{"X-Hub-Key":"invalid"},{**self.h,"X-Forwarded-For":"192.0.2.1"},
                        {**self.h,"X-Agent-Secret":"fixture"},{**self.h,"Origin":"https://invalid.invalid"},
                        {**self.h,"Host":"invalid.invalid"},{**self.h,"Sec-Fetch-Site":"cross-site"}):
            self.assertEqual(self.client.get(api,headers=headers).status_code,403)
        self.assertEqual(self.client.get(api+"?key=fixture",headers=self.h).status_code,403)
        self.assertEqual(self.client.post(api,headers={"X-Hub-Key":self.key},json={"op":"disable","id":"hub.skyline","revision":0}).status_code,403)
        self.assertEqual(self.state()["revision"],0)
    def test_similarity_immediate_and_native_pending(self):
        s=self.act("disable","hub.model-similarity")
        row=next(r for r in s["modules"] if r["id"]=="hub.model-similarity")
        self.assertFalse(row["effectiveEnabled"]);self.assertFalse(s["restartRequired"])
        response=self.client.post("/api/v5/dubias/round",headers=self.h,json={})
        self.assertEqual(response.status_code,404)
        s=self.act("enable","hub.model-similarity");self.assertTrue(self.enabled(self.hub,"hub.model-similarity"))
        s=self.act("disable","hub.skyline")
        row=next(r for r in s["modules"] if r["id"]=="hub.skyline")
        self.assertFalse(row["effectiveEnabled"]);self.assertEqual(row["runtimeState"],"disable-pending-restart")
        self.assertEqual(s["restartRequiredIds"],["hub.skyline"])
        self.assertFalse(self.enabled(self.hub,"hub.skyline"))
        self.assertTrue(self.hub.module_at_start["hub.skyline"])
        self.assertTrue(self.enabled(self.hub,"hub.mistralember"))
        s=self.act("enable","hub.skyline");self.assertFalse(s["restartRequired"])
    def test_remote_catalog_offline(self):
        result=self.get("/api/modules/catalog");self.assertEqual(result.status_code,200)
        s=result.json();self.assertEqual(s["connection"],"disconnected")
        out=self.client.post("/api/modules/catalog",headers=self.h,json={"op":"refresh","revision":s["revision"]})
        self.assertEqual(out.status_code,200);self.assertFalse(out.json()["ok"])
        self.assertEqual(out.json()["error"],"github-connection-needed")
    def test_profile_isolation_and_restart_flag(self):
        self.act("disable","hub.telegram")
        from hub_core import Hub
        from hub_api import create_app, module_enabled
        # Restarting only the module registry in this synthetic root establishes
        # a new physical startup mask without touching the old running process.
        same=create_app(self.hub)
        self.assertFalse(module_enabled(self.hub,"hub.telegram"))
        self.assertFalse(self.hub.module_at_start["hub.telegram"])
        from fastapi.testclient import TestClient
        with TestClient(same,base_url=BASE,client=("127.0.0.1",40123)) as cl:
            d=cl.get("/api/modules",headers=self.h).json();self.assertFalse(d["restartRequired"])
            d=cl.post("/api/modules",headers=self.h,json={"op":"enable","id":"hub.telegram","revision":d["revision"]}).json()
            row=next(r for r in d["modules"] if r["id"]=="hub.telegram")
            self.assertTrue(row["enabled"]);self.assertFalse(row["effectiveEnabled"])
            self.assertEqual(row["runtimeState"],"enable-pending-restart")
        other=Hub(str(self.root),profile="another-fixture",port=PORT+1)
        try:
            create_app(other)
            self.assertTrue(all(other.module_requested.values()))
        finally:other.shutdown()
    def test_native_connect_is_explicit_and_secret_free(self):
        api="/api/modules/catalog/connect"
        # There is no native dialog in the ASGI test host.
        self.assertEqual(self.client.post(api,headers=self.h,json={"confirm":True}).status_code,409)
        self.assertEqual(self.client.post(api,headers=self.h,json={"confirm":True,"token":"fixture-not-used"}).status_code,400)
        from hub_api import create_app
        from fastapi.testclient import TestClient
        class Signal:
            def __init__(self):self.emitted=[]
            def emit(self,generation):self.emitted.append(generation)
        class UI:
            module_catalog_auth_sig=Signal()
        ui=UI();app=create_app(self.hub,ui_bridge=ui)
        with TestClient(app,base_url=BASE,client=("127.0.0.1",40123)) as cl:
            self.assertEqual(cl.post(api,headers=self.h,json={"confirm":False}).status_code,400)
            out=cl.post(api,headers=self.h,json={"confirm":True})
            self.assertEqual(out.json(),{"ok":True,"pending":True})
            self.assertEqual(len(ui.module_catalog_auth_sig.emitted),1)
            self.assertEqual(cl.post(api,headers=self.h,json={"confirm":True}).status_code,409)
            status=cl.get("/api/modules/catalog",headers=self.h).json()
            self.assertTrue(status["pending"]);self.assertEqual(status["connection"],"disconnected")
            out=cl.post("/api/modules/catalog/disconnect",headers=self.h,json={"confirm":True}).json()
            self.assertFalse(out["pending"]);self.assertEqual(out["connection"],"disconnected")
            self.assertFalse(self.hub.module_credential.connected())

    def test_stale_revision_cannot_reverse_disable(self):
        d=self.state()
        self.act("disable","hub.skyline")
        reply=self.client.post("/api/modules",headers=self.h,json={"op":"enable","id":"hub.skyline","revision":d["revision"]})
        self.assertEqual(reply.status_code,409)
        self.assertFalse(self.enabled(self.hub,"hub.skyline"))

    def test_request_shape_and_quota(self):
        api="/api/modules"
        for raw in (b'{"op":"disable","op":"enable"}',b'[]',b'x'*40000):
            r=self.client.post(api,headers={**self.h,"Content-Type":"application/json"},content=raw)
            self.assertIn(r.status_code,(400,413));self.assertEqual(self.state()["revision"],0)


if __name__=="__main__":
    unittest.main(verbosity=2)
