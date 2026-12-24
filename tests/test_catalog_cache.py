"""Offline cache, atomicity and real Registry install/update/rollback tests; synthetic folders only."""
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import catalog_cache as cache, catalog_remote as rc, registry

def canonical(m):
    return json.dumps(m,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
def pack(ver, *, name="sample.stars", title="Stars", step=1):
    data={"manifestVersion":1,"hubApi":"1.0","id":name,"version":ver,
          "name":{"en":title,"uk":"Зірки"},"summary":{"uk":"Тест","en":"Test counter"},
          "permissions":["module.storage"],"contributes":["sidebar.items@1","navigation.routes@1"],
          "view":{"type":"counter","label":{"uk":"Значення","en":"Value"},"icon":"star"},
          "command":{"id":"increment","label":{"uk":"Додати","en":"Add"},"step":step}}
    raw=canonical(data); zip_=registry.pack(raw)
    pin=rc.Entry(name,ver,name+"-"+ver+".zip",len(zip_),hashlib.sha256(zip_).hexdigest())
    return pin,raw

class Source:
    def __init__(self,all_data): self.data=all_data;self.calls=[];self.fail=False
    def fetch(self,snap,mid,version,credential=None):
        self.calls.append((snap.commit,mid,version,credential is not None))
        if self.fail: raise rc.CatalogError("connection-unavailable")
        return self.data[mid,version]

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="hub-cache-test-",dir=ROOT/"tests")
        self.addCleanup(self.tmp.cleanup)
        self.app=Path(self.tmp.name)
        self.c=cache.ModuleCache(self.app/"runtime"/"module-catalog")
        self.p1,self.r1=pack("1.0.0")
        self.p2,self.r2=pack("1.1.0",step=2)
        self.p3,self.r3=pack("2.0.0",name="sample.garden")
        self.a=rc.CatalogSnapshot("a"*40,(self.p1,))
        self.b=rc.CatalogSnapshot("b"*40,(self.p1,self.p2,self.p3))
        self.src=Source({(p.id,p.version):r for p,r in ((self.p1,self.r1),(self.p2,self.r2),(self.p3,self.r3))})
    def stage(self,snap,pin,**kw):
        return self.c.stage(self.src,snap,pin.id,pin.version,revision=self.c.status()["revision"],**kw)
    def test01_pristine_queries_create_no_directories(self):
        self.assertEqual(self.c.status(),{"revision":0,"commit":None,"cached":0,"canRollbackCatalog":False})
        self.assertIsNone(self.c.snapshot());self.assertEqual(self.c.rows(),{})
        self.assertFalse(self.c.root.exists())
    def test02_remember_index_without_download(self):
        out=self.c.remember(self.a,revision=0)
        self.assertEqual(out["commit"],self.a.commit);self.assertEqual(out["cached"],0)
        self.assertEqual(self.c.snapshot(),self.a);self.assertFalse(self.src.calls)
        with self.assertRaisesRegex(cache.CacheError,"not-cached"):
            self.c.get(self.p1.id,self.p1.version)
    def test03_verified_stage_and_new_instance_offline(self):
        s=self.stage(self.a,self.p1,credential="fixture-only")
        self.assertEqual(self.src.calls,[(self.a.commit,self.p1.id,self.p1.version,True)])
        self.assertEqual(s["cached"],1);other=cache.ModuleCache(self.c.root)
        self.assertEqual(other.get(self.p1.id,self.p1.version),self.r1)
        self.assertEqual(other.rows(),{self.p1.id:{self.p1.version:self.r1}})
        self.assertEqual(other.snapshot(),self.a)
        for path in self.c.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"fixture-only",path.read_bytes())
    def test04_same_snapshot_idempotence_no_network(self):
        self.stage(self.a,self.p1);self.src.fail=True
        self.stage(self.a,self.p1)
        self.assertEqual(len(self.src.calls),1);self.assertEqual(self.c.status()["revision"],1)
    def test05_new_index_without_replacing_old_files(self):
        self.stage(self.a,self.p1)
        self.stage(self.b,self.p2);self.src.fail=True
        self.assertEqual(self.c.get(self.p1.id,self.p1.version),self.r1)
        self.assertEqual(self.c.get(self.p2.id,self.p2.version),self.r2)
        self.assertEqual(self.c.status(),{"commit":self.b.commit,"revision":2,"cached":2,"canRollbackCatalog":True})
    def test06_catalog_rollback_preserves_new_inventory(self):
        self.stage(self.a,self.p1);self.stage(self.b,self.p2)
        self.c.rollback_catalog(revision=2)
        self.assertEqual(self.c.snapshot(),self.a)
        self.assertEqual(self.c.status()["cached"],2)
        self.assertEqual(self.c.get(self.p2.id,self.p2.version),self.r2)
    def test07_new_network_failure_not_published(self):
        self.stage(self.a,self.p1);before=self.c.status();self.src.fail=True
        with self.assertRaisesRegex(rc.CatalogError,"connection-unavailable"):
            self.stage(self.b,self.p2)
        self.assertEqual(self.c.status(),before);self.assertEqual(self.c.snapshot(),self.a)
    def test08_stale_before_any_network(self):
        self.c.remember(self.a,revision=0)
        with self.assertRaisesRegex(cache.CacheError,"stale-cache-revision"):
            self.c.stage(self.src,self.b,self.p2.id,self.p2.version,revision=0)
        self.assertFalse(self.src.calls)
    def test09_change_during_network_aborts_publish(self):
        self.c.remember(self.a,revision=0)
        def race(snap,mid,ver,credential=None):
            self.c.remember(self.b,revision=1)
            return self.r2
        with patch.object(self.src,"fetch",new=race):
            with self.assertRaisesRegex(cache.CacheError,"stale-cache-revision"):
                self.c.stage(self.src,self.b,self.p2.id,self.p2.version,revision=1)
        self.assertEqual(self.c.status()["cached"],0)
    def test10_immutable_release_across_catalog_retirement(self):
        self.stage(self.a,self.p1)
        empty=rc.CatalogSnapshot("c"*40,())
        self.c.remember(empty,revision=1)
        replaced,_=pack("1.0.0",title="Modified")
        with self.assertRaisesRegex(cache.CacheError,"retained-package-changed"):
            self.c.remember(rc.CatalogSnapshot("d"*40,(replaced,)),revision=2)
    def test11_commit_cannot_be_reissued_with_new_index(self):
        self.c.remember(self.a,revision=0)
        revised=rc.CatalogSnapshot(self.a.commit,(self.p1,self.p2))
        with self.assertRaisesRegex(cache.CacheError,"commit-rewritten"):
            self.c.remember(revised,revision=1)
    def test12_incorrect_client_bytes_never_written(self):
        self.src.data[self.p1.id,self.p1.version]=self.r2
        with self.assertRaisesRegex(cache.CacheError,"package-integrity"):
            self.stage(self.a,self.p1)
        self.assertFalse(self.c.root.exists())
    def test13_pointer_write_failure_retains_last_selection(self):
        self.stage(self.a,self.p1)
        orig=registry.atomic
        def fail(path,raw):
            if path.name=="active.json": raise OSError("simulated-write-failure")
            return orig(path,raw)
        with patch.object(registry,"atomic",new=fail):
            with self.assertRaisesRegex(OSError,"simulated-write"):
                self.stage(self.b,self.p2)
        self.assertEqual(self.c.snapshot(),self.a)
        self.assertEqual(self.c.status()["cached"],1)
        self.assertEqual(self.c.get(self.p1.id,self.p1.version),self.r1)
    def test14_builtins_never_overwritten(self):
        self.stage(self.a,self.p1)
        builtins={self.p1.id:{self.p1.version:b"trusted local source"}}
        with self.assertRaisesRegex(cache.CacheError,"module-conflict"):
            cache.merge_rows(builtins,self.c.rows())
        issues=[]
        self.assertEqual(self.c.registry_source(lambda:builtins,on_issue=issues.append)(),builtins)
        self.assertEqual(issues,["module-conflict"])
    def test15_corruption_quarantines_only_affected_package(self):
        self.stage(self.a,self.p1);self.stage(self.b,self.p2)
        obj=self.c.root/"objects"/(self.p1.sha256+".zip")
        obj.write_bytes(b"changed")
        with self.assertRaisesRegex(cache.CacheError,"cached-file-integrity"): self.c.rows()
        issues=[];res=self.c.registry_source(lambda:{"local.trusted":{"0.1.0":b"ok"}},on_issue=issues.append)()
        self.assertIn("local.trusted",res);self.assertEqual(res[self.p1.id],{self.p2.version:self.r2})
        self.assertEqual(issues,["cached-package-unavailable"])
    def test16_no_live_credential_or_network_for_install(self):
        self.stage(self.a,self.p1);self.stage(self.b,self.p2)
        self.src.fail=True
        reg=registry.Registry(self.app,catalog_provider=self.c.registry_source(lambda:{}))
        def act(op,**args):
            snap=reg.snapshot()
            return reg.act({"id":self.p1.id,"op":op,"revision":snap["revision"],**args})
        act("install",targetVersion="1.0.0");act("enable");act("increment")
        act("update",targetVersion="1.1.0");act("increment")
        self.assertEqual(reg.snapshot()["items"][0]["value"],3)
        self.c.rollback_catalog(revision=self.c.status()["revision"])
        self.assertEqual(reg.snapshot()["items"][0]["version"],"1.1.0")
        act("rollback")
        m=reg.snapshot()["items"][0]
        self.assertEqual((m["version"],m["value"],m["enabled"]),("1.0.0",3,True))
        self.assertEqual(len(self.src.calls),2)
    def test17_tampered_pointer_untrusted_path_refused(self):
        self.stage(self.a,self.p1)
        p=self.c.root/"active.json";v=json.loads(p.read_bytes());v["active"]="../unsafe";p.write_bytes(cache.canonical(v))
        with self.assertRaisesRegex(cache.CacheError,"cache-pointer"): self.c.status()
        issues=[]
        self.assertEqual(self.c.registry_source(lambda:{"safe":{}},on_issue=issues.append)(),{"safe":{}})
        self.assertEqual(issues,["cache-unavailable"])
    def test18_tampered_record_cannot_authorize_artifacts(self):
        self.stage(self.a,self.p1)
        ptr=json.loads((self.c.root/"active.json").read_bytes());p=self.c.root/"records"/(ptr["inventory"]+".json")
        p.write_bytes(b'{}')
        with self.assertRaisesRegex(cache.CacheError,"cached-file-integrity"): self.c.get(self.p1.id,self.p1.version)
    def test19_empty_and_stale_rollback(self):
        self.c.remember(self.a,revision=0)
        with self.assertRaisesRegex(cache.CacheError,"no-previous-catalog"): self.c.rollback_catalog(revision=1)
        self.c.remember(self.b,revision=1)
        with self.assertRaisesRegex(cache.CacheError,"stale-cache-revision"): self.c.rollback_catalog(revision=1)
    def test20_concurrent_publication_is_locked(self):
        self.c.remember(self.a,revision=0)
        with cache.gate(self.c.root/".module-cache.lock"):
            with self.assertRaisesRegex(cache.CacheError,"cache-busy"): self.c.remember(self.b,revision=1)
        self.assertEqual(self.c.snapshot(),self.a)
    def test21_new_generation_does_not_overwrite_release_files(self):
        self.stage(self.a,self.p1);p=self.c.root/"objects"/(self.p1.sha256+".zip")
        before=(p.stat().st_mtime_ns,p.read_bytes())
        self.stage(self.b,self.p2);self.assertEqual((p.stat().st_mtime_ns,p.read_bytes()),before)
    def test22_catalog_removed_modules_remain_available_for_rollback(self):
        self.stage(self.a,self.p1)
        self.c.remember(rc.CatalogSnapshot("c"*40,()),revision=1)
        self.assertEqual(self.c.snapshot().entries,())
        self.assertEqual(self.c.rows(),{self.p1.id:{self.p1.version:self.r1}})

if __name__=="__main__":
    unittest.main(verbosity=2)
