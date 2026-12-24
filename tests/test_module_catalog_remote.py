"""Rebuilt module catalogue: offline tests against synthetic owner repository data."""
from pathlib import Path
import hashlib
import http.client
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"_system/hub"))
import module_catalog_remote as cat
COMMIT_A="a"*40; COMMIT_B="b"*40; COMMIT_C="c"*40
def enc(o):return json.dumps(o,ensure_ascii=False,separators=(",",":")).encode("utf-8")
def make(v="1.0.0",id="local.demo",label="Demo"):
    return enc({"id":id,"version":v,"apiVersion":1,"title":{"uk":"Demo","en":label},
                "description":{"uk":"Test","en":"Test"},"permissions":["module.storage"],
                "panel":{"fields":[{"id":"toggle","kind":"toggle","label":{"uk":"Test","en":"Test"},"default":False}]}})
def pin(raw):
    m=json.loads(raw);return cat.Entry(m["id"],m["version"],f"catalog/{m['id']}/{m['version']}/module.json",
                                    hashlib.sha256(raw).hexdigest(),len(raw))
def validate(raw,expected_id):
    # The optional dependency-injection path is a test of transport independent of registry implementation.
    x=cat._loads(raw,cat.MAX_MANIFEST)
    if x["id"]!=expected_id or "panel" not in x or "script" in x:raise ValueError("invalid")
    return x
class Fixture:
    def __init__(self):
        self.commit=COMMIT_A;self.history={};self.calls=[];self.fail=None;self.ref_override=None
    def set(self,commit,*packages):
        self.history[commit]={p.path:raw for raw in packages for p in [pin(raw)]}
        self.history[commit]["catalog/index.json"]=enc({"schema":1,"modules":[pin(raw).record() for raw in packages]})
    def __call__(self,path,*,credential,limit,accept):
        self.calls.append((path,credential is not None,limit,accept))
        if self.fail:raise self.fail
        if path==cat.REF:
            return enc(self.ref_override or {"ref":"refs/heads/main","object":{"type":"commit","sha":self.commit}})
        route,commit=path.split("?ref=");return self.history[commit][route.split("/contents/")[1]]
class Cases(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="_catalog-fixture-");self.addCleanup(self.tmp.cleanup)
        self.app=Path(self.tmp.name)
        self.transport=Fixture();self.one=make();self.two=make("1.1.0")
        self.transport.set(COMMIT_A,self.one,self.two);self.reads=0;self.connected=True
        def obtain():
            self.reads+=1;return "test-only-value" if self.connected else None
        self.c=cat.ModuleCatalog(self.app,credential_provider=obtain,transport=self.transport,validator=validate)
    def act(self,op,**kw):return self.c.action(dict(op=op,revision=self.c.status()["revision"],**kw))
    def get(self,version="1.0.0"):return self.act("download",id="local.demo",version=version)
    def init(self):
        self.assertTrue(self.act("refresh")["ok"]);r=self.get();self.assertTrue(r["ok"],r)
        return r
    def test01_default_disconnected_is_no_io(self):
        c=cat.ModuleCatalog(self.app,transport=self.transport,validator=validate)
        self.assertEqual(c.status()["connection"],"disconnected");self.assertFalse(self.c.rows())
        self.assertEqual(c.action({"op":"refresh","revision":0})["error"],"github-connection-needed")
        self.assertEqual(c.action({"op":"download","revision":0,"id":"local.demo","version":"1.0.0"})["error"],"github-connection-needed")
        self.assertFalse(self.transport.calls);self.assertEqual(self.reads,0)
        self.assertFalse((self.app/"Modules").exists())
    def test02_refresh_pins_exact_commit_and_download_checks_bytes(self):
        s=self.init();self.assertEqual(s["commit"],COMMIT_A);self.assertEqual(s["retained"],1)
        self.assertEqual(self.c.manifest("local.demo","1.0.0"),self.one)
        self.assertEqual(self.reads,2)
        paths=[x[0] for x in self.transport.calls]
        self.assertEqual(paths,[cat.REF,cat.REPO+"/contents/catalog/index.json?ref="+COMMIT_A,
                            cat.REPO+"/contents/catalog/local.demo/1.0.0/module.json?ref="+COMMIT_A])
        self.assertNotIn("test-only-value",self.c.meta.read_text("ascii"));self.assertNotIn("path",s["entries"][0])
        row=self.c.rows()[0];self.assertEqual(row["sha256"],pin(self.one).sha256);self.assertEqual(Path(row["path"]).read_bytes(),self.one)
    def test03_retained_package_reopens_without_credentials(self):
        self.init();self.connected=False
        reads=self.reads;calls=len(self.transport.calls)
        self.assertEqual(self.c.manifest("local.demo","1.0.0"),self.one)
        self.assertTrue(self.get()["ok"]);self.assertEqual((self.reads,len(self.transport.calls)),(reads,calls))
    def test04_new_commit_and_retired_package_preserved(self):
        self.init();self.transport.set(COMMIT_B,self.two);self.transport.commit=COMMIT_B
        r=self.act("refresh");self.assertTrue(r["ok"]);self.assertEqual(r["retained"],1)
        self.assertEqual(self.c.manifest("local.demo","1.0.0"),self.one)
        self.assertTrue(self.get("1.1.0")["ok"]);self.assertEqual(len(self.c.rows()),2)
    def test05_cannot_replace_same_version_after_retirement_even_if_never_installed(self):
        self.act("refresh");self.transport.set(COMMIT_B,self.two);self.transport.commit=COMMIT_B;self.act("refresh")
        self.transport.set(COMMIT_C,make(label="tampered"));self.transport.commit=COMMIT_C
        self.assertEqual(self.act("refresh")["error"],"immutable-version");self.assertEqual(self.c.status()["commit"],COMMIT_B)
    def test06_network_failure_keeps_catalog_and_candidate(self):
        s=self.init();self.transport.fail=OSError("test-only-private-response")
        r=self.act("refresh");self.assertEqual(r["error"],"catalog-unavailable");self.assertEqual((r["revision"],r["retained"]),(s["revision"],1))
        self.assertNotIn("private-response",json.dumps(r))
    def test07_invalid_package_cannot_publish(self):
        self.act("refresh");path=pin(self.one).path;self.transport.history[COMMIT_A][path]=b"x"*len(self.one)
        self.assertEqual(self.get()["error"],"manifest-integrity");self.assertEqual(self.c.rows(),[])
        self.assertFalse(self.c._destination(pin(self.one)).exists())
    def test08_identity_or_harmful_manifest_failure(self):
        raw=enc({**json.loads(self.one),"script":"disabled-synthetic"})
        self.transport.set(COMMIT_A,raw);self.act("refresh");self.assertEqual(self.get()["error"],"manifest-integrity")
    def test09_path_refusal_and_duplicate_pins(self):
        row=pin(self.one).record()
        for test in ({**row,"path":"https://another.invalid/x"}, {**row,"id":"hub.telegram"}, {**row,"version":"../x"}):
            self.transport.history[COMMIT_A]["catalog/index.json"]=enc({"schema":1,"modules":[test]})
            self.assertEqual(self.act("refresh")["error"],"catalog-integrity")
        self.transport.history[COMMIT_A]["catalog/index.json"]=enc({"schema":1,"modules":[row,row]})
        self.assertEqual(self.act("refresh")["error"],"catalog-integrity")
    def test10_stale_revision_never_calls_network(self):
        self.act("refresh");n=len(self.transport.calls)
        self.assertEqual(self.c.action({"op":"refresh","revision":0})["error"],"stale-revision");self.assertEqual(len(self.transport.calls),n)
    def test11_renderer_may_not_supply_tokens_or_repo(self):
        for body in ({"op":"refresh","revision":0,"token":"placeholder"},{"op":"refresh","revision":0,"url":"https://different.invalid"},
                     {"op":"download","revision":0,"id":"../etc","version":"1.0.0"},{"op":"refresh","revision":True}):
            self.assertEqual(self.c.action(body)["error"],"invalid-request")
        self.assertFalse(self.transport.calls)
    def test12_corrupted_cache_never_loads(self):
        r=self.init();path=self.c._destination(pin(self.one));path.write_bytes(b"damage")
        self.assertFalse(self.c.rows());self.assertEqual(self.c.status()["retained"],0)
        self.assertEqual(self.get()["error"],"manifest-integrity");self.assertEqual(self.c.status()["revision"],r["revision"])
    def test13_modified_metadata_fails_closed(self):
        self.init();self.c.meta.write_bytes(b"{}")
        self.assertFalse(self.c.status()["ok"]);self.assertFalse(self.c.rows())
    def test14_other_profile_has_no_catalog_authority(self):
        self.init()
        c=cat.ModuleCatalog(self.app,profile="second",transport=self.transport,validator=validate)
        self.assertIsNone(c.status()["commit"]);self.assertFalse(c.rows())
        with self.assertRaises(cat.CatalogError):c.manifest("local.demo","1.0.0")
    def test15_public_explicit_connection_no_native_token(self):
        c=cat.ModuleCatalog(self.app,transport=self.transport,validator=validate,private=False)
        r=c.action({"op":"refresh","revision":0});self.assertTrue(r["ok"]);self.assertEqual(r["connection"],"public")
        r=c.action({"op":"download","revision":r["revision"],"id":"local.demo","version":"1.0.0"})
        self.assertTrue(r["ok"]);self.assertTrue(all(not req[1] for req in self.transport.calls))
    def test16_remote_url_allowlist_hard_stops(self):
        for path in ("/outside",cat.REPO+"/contents/users?ref="+COMMIT_A,
                     cat.REPO+"/contents/catalog/../x?ref="+COMMIT_A,cat.REPO+"/contents/catalog/index.json?ref=main"):
            with patch("http.client.HTTPSConnection") as network:
                with self.assertRaises(cat.CatalogError):cat._remote(path)
                network.assert_not_called()
    def test17_redirect_and_oversize_rejected_no_retry(self):
        class Resp:
            def __init__(self,status,n):self.status=status;self.n=n
            def getheader(self,k,default=None):return str(self.n) if k=="Content-Length" else default
            def read(self,n):return b"x"*(n+1)
        for status,n,err in ((302,4,"redirect-refused"),(200,9999999,"catalog-integrity"),(401,0,"authentication-required")):
            with patch("http.client.HTTPSConnection") as network:
                c=network.return_value;c.getresponse.return_value=Resp(status,n)
                with self.assertRaisesRegex(cat.CatalogError,err):cat._remote(cat.REF,limit=20)
                self.assertEqual(network.call_count,1);self.assertEqual(c.request.call_count,1)
    def test18_ref_must_be_immutable_commit(self):
        self.transport.ref_override={"ref":"refs/heads/main","object":{"type":"tag","sha":COMMIT_A}}
        self.assertEqual(self.act("refresh")["error"],"catalog-integrity")
        self.assertEqual(len(self.transport.calls),1)
    def test19_crossprocess_os_lock_returns_busy(self):
        self.c.packages.mkdir(parents=True)
        with cat._profile_lock(self.c.lock):
            n=len(self.transport.calls);self.assertEqual(self.act("refresh")["error"],"catalog-busy")
            self.assertEqual(len(self.transport.calls),n)
    def test20_shared_package_conflict_never_overwrites(self):
        self.act("refresh");p=self.c._destination(pin(self.one));p.parent.mkdir(parents=True);p.write_bytes(b"old")
        self.assertEqual(self.get()["error"],"local-conflict");self.assertEqual(p.read_bytes(),b"old")
    def test21_hardlink_path_rejected(self):
        self.init();p=self.c._destination(pin(self.one));os.link(p,self.app/"alias")
        self.assertFalse(self.c.rows());self.assertEqual(self.get()["error"],"manifest-integrity")
    def test22_registry_validation_actual_if_available(self):
        try:from hub_modules import validate_local_manifest
        except ImportError:self.skipTest("Await staged registry integration")
        self.c.validator=validate_local_manifest
        self.init();self.assertEqual(self.c.manifest("local.demo","1.0.0"),self.one)


    def test23_actual_registry_install_update_rollback_and_retain_settings(self):
        import shutil
        from hub_modules import ModuleRegistry,validate_local_manifest,ModuleError
        shutil.copytree(ROOT/"_system/modules/builtin",self.app/"_system/modules/builtin")
        state=self.app/"profile"
        self.c=cat.ModuleCatalog(self.app,state_dir=state,credential_provider=self.c.credential_provider,transport=self.transport)
        self.init()
        reg=ModuleRegistry(self.app,state_dir=state,catalog_provider=self.c.rows)
        def snapshot():return reg.snapshot()
        def row():return next(m for m in snapshot()["modules"] if m["id"]=="local.demo")
        def op(operation,**args):
            return reg.act(dict(op=operation,id="local.demo",revision=snapshot()["revision"],**args))
        self.assertFalse(row()["installed"]);self.assertTrue(self.get("1.1.0")["ok"])
        with self.assertRaises(ModuleError):
            op("install",targetVersion="1.0.0",manifestHash="0"*64)
        op("install",targetVersion="1.0.0",manifestHash=pin(self.one).sha256)
        self.assertTrue(row()["installed"]);self.assertTrue(row()["enabled"])
        op("setting",manifestHash=pin(self.one).sha256,field="toggle",value=True)
        op("update",targetVersion="1.1.0",manifestHash=pin(self.two).sha256)
        self.assertEqual((row()["installedVersion"],row()["settings"]["toggle"]),("1.1.0",True))
        self.transport.set(COMMIT_B);self.transport.commit=COMMIT_B;self.act("refresh")
        active_calls=len(self.transport.calls);self.connected=False
        op("rollback",targetVersion="1.0.0",manifestHash=pin(self.one).sha256)
        self.assertEqual((row()["installedVersion"],row()["settings"]["toggle"]),("1.0.0",True))
        self.assertEqual(len(self.transport.calls),active_calls)
        op("uninstall")
        self.assertFalse(row()["installed"]);self.assertEqual(len(self.c.rows()),2)

    def test24_commit_pointer_does_not_race_branch_update(self):
        self.act("refresh")
        self.transport.set(COMMIT_B,make(label="tampered"));self.transport.commit=COMMIT_B
        out=self.get()
        self.assertTrue(out["ok"]);self.assertEqual(self.c.manifest("local.demo","1.0.0"),self.one)
        self.assertTrue(self.transport.calls[-1][0].endswith(COMMIT_A))

    def test25_atomic_failure_leaves_no_authorized_candidate(self):
        self.act("refresh")
        with patch.object(cat,"_atomic",side_effect=PermissionError("fixture")):
            self.assertEqual(self.get()["error"],"catalog-unavailable")
        self.assertFalse(self.c.rows());self.assertEqual(self.c.status()["revision"],1)
        self.assertTrue(self.get()["ok"]);self.assertEqual(len(self.c.rows()),1)



    def test26_contract_matches_registry_limits(self):
        from hub_modules import MAX_MANIFEST,MAX_MODULES,ID
        self.assertEqual(cat.MAX_MANIFEST,MAX_MANIFEST)
        self.assertEqual(cat.MAX_RETAINED,MAX_MODULES*8)
        for name in ("local.good","local.1bad","local.-bad","local.a","hub.good"):
            self.assertEqual(bool(cat.MID.fullmatch(name)),bool(ID.fullmatch(name)))
    @unittest.skipUnless(os.name=="nt","Windows transient file-sharing reproduction")
    def test27_publish_retries_transient_safe_share_violation(self):
        import errno
        self.act("refresh")
        original=os.rename;calls=[]
        def scanner(src,dest):
            calls.append(dest)
            if len(calls)==1:
                ex=OSError(errno.EACCES,"fixture");ex.winerror=5;raise ex
            return original(src,dest)
        with patch("module_catalog_remote.os.rename",side_effect=scanner):
            r=self.get()
        self.assertTrue(r["ok"],r);self.assertEqual(len(calls),2);self.assertEqual(self.c.manifest("local.demo","1.0.0"),self.one)
    def test28_concurrent_candidate_never_overwritten(self):
        import errno
        self.act("refresh")
        def other(src,dst):
            Path(dst).write_bytes(b"fixture-concurrent")
            ex=OSError(errno.EACCES,"fixture");ex.winerror=5;raise ex
        with patch("module_catalog_remote.os.rename",side_effect=other):
            r=self.get()
        self.assertFalse(r["ok"]);self.assertFalse(self.c.rows())
        self.assertEqual(self.c._destination(pin(self.one)).read_bytes(),b"fixture-concurrent")


    def test29_native_profile_name_contract(self):
        for profile in ("alpha.beta","test_profile","test-01","тестова"):
            m=cat.ModuleCatalog(self.app,profile=profile,transport=self.transport)
            self.assertEqual(m.status()["connection"],"disconnected")
        for profile in ("/etc","..","alpha.","a"*65,"x:y"):
            with self.assertRaises(cat.CatalogError):cat.ModuleCatalog(self.app,profile=profile)

if __name__=="__main__":unittest.main(verbosity=2)
