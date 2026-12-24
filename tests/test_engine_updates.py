"""Offline update-contract suite. All writes occur in a throwaway synthetic directory."""
from pathlib import Path
import contextlib
import dataclasses
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import engine_updates as u

def bundle(ver="2.6.7", *, rows=None, release_id=150):
    payload = ("FAKE signed by fixture:" + ver).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in (rows if rows is not None else [("opencode.exe", payload)]):
            z.writestr(zipfile.ZipInfo(name, (2026,1,1,0,0,0)), data)
    raw = out.getvalue()
    sha = u.digest(raw)
    sums = (sha + "  " + u.ASSET + "\n").encode()
    tag = "v"+ver
    def row(name, data):
        return {"name":name, "size":len(data), "digest":"sha256:"+u.digest(data),
                "state":"uploaded", "browser_download_url":f"{u.ORIGIN}/download/{tag}/{name}"}
    meta = {"id":release_id, "immutable":True, "draft":False, "prerelease":False,
            "tag_name":tag, "html_url":f"{u.ORIGIN}/tag/{tag}",
            "assets":[row(u.ASSET, raw), row("SHA256SUMS", sums)]}
    rel = u.release_manifest(meta, sums)
    return raw, rel, meta, sums

def fixture_sign(p):
    return p.read_bytes().startswith(b"FAKE signed by fixture:")

def fixture_probe(p, blank, v):
    assert blank.is_dir() and not list(blank.iterdir())
    (blank/"canary-only").write_text("temporary", encoding="utf8")
    return u.Proof(v, "1.0", True, True, True, True)

class Cases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="hub-update-test-", dir=ROOT/"tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/"store"
        self.s = u.UpdateStore(self.root, fixture_probe, publisher=fixture_sign)
        self.a, self.a_rel, self.meta, self.sums = bundle()
        self.b, self.b_rel, _, _ = bundle("2.7.0", release_id=177)

    def start(self):
        self.s.stage(self.a_rel, io.BytesIO(self.a))
        self.s.activate(self.a_rel, revision=0)
    def next(self):
        self.s.stage(self.b_rel, io.BytesIO(self.b))
    def test01_status_is_side_effect_free(self):
        self.assertEqual(self.s.status(), {"active":None,"previous":None,"revision":0})
        self.assertFalse(self.root.exists())
    def test02_official_immutable_fields(self):
        self.assertEqual(self.a_rel.url, u.ORIGIN+"/download/v2.6.7/"+u.ASSET)
        with self.assertRaisesRegex(u.UpdateError,"not-immutable-stable"):
            u.release_manifest(dict(self.meta, immutable=False), self.sums)
        for prop in ("draft","prerelease"):
            with self.assertRaisesRegex(u.UpdateError,"not-immutable-stable"):
                u.release_manifest(dict(self.meta, **{prop:True}), self.sums)
    def test03_semver_and_origin(self):
        for v in ("../bin","2.7.0-rc.1","2.7.00","v2.7.0","2..7","86753099.1.1"):
            with self.assertRaises(u.UpdateError):
                u.version(v)
        with self.assertRaisesRegex(u.UpdateError,"wrong-repository"):
            u.release_manifest(dict(self.meta,html_url="https://example.org"), self.sums)
        self.meta["assets"][0]["browser_download_url"]="https://example.org/file"
        with self.assertRaisesRegex(u.UpdateError,"asset-origin"):
            u.release_manifest(self.meta, self.sums)
    def test04_checksum_and_zip_digest(self):
        with self.assertRaisesRegex(u.UpdateError,"checksum-file"):
            u.release_manifest(self.meta, self.sums[:-1])
        self.meta["assets"][0]["digest"] = "sha256:"+"0"*64
        with self.assertRaisesRegex(u.UpdateError,"checksum-entry"):
            u.release_manifest(self.meta, self.sums)
    def test05_ambiguous_immutable_assets(self):
        self.meta["assets"].append(dict(self.meta["assets"][0]))
        with self.assertRaisesRegex(u.UpdateError,"ambiguous-asset"):
            u.release_manifest(self.meta,self.sums)
    def test06_redirect_policy(self):
        for good in ("https://github.com/x","https://release-assets.githubusercontent.com/x","https://api.github.com/x"):
            self.assertEqual(u.allowed_https(good),good)
        for bad in ("http://github.com/x","https://github.com.other.invalid/files","https://api.github.com:1234",
                    "https://demo@github.com/x","file:///C:/file"):
            with self.assertRaises(u.UpdateError):
                u.allowed_https(bad)
    def test07_double_checksum_entry(self):
        sums = self.sums+self.sums
        self.meta["assets"][1].update(size=len(sums),digest="sha256:"+u.digest(sums))
        with self.assertRaisesRegex(u.UpdateError,"checksum-entry"):
            u.release_manifest(self.meta,sums)
    def test08_staging_is_atomic_and_nonactive(self):
        self.assertEqual(self.s.stage(self.a_rel,io.BytesIO(self.a)), "2.6.7")
        self.assertIsNone(self.s.status()["active"])
        slot = self.root/"slots"/"2.6.7"
        self.assertEqual({p.name for p in slot.iterdir()}, {"opencode.exe",u.ASSET,"receipt.json"})
        self.assertEqual(list((self.root/"scratch").iterdir()),[])
        self.assertEqual((slot/u.ASSET).read_bytes(),self.a)
    def test09_bad_and_overlong_archives_clean_stage(self):
        for raw in (self.a+b"x",self.a[:-1],b"X"+self.a[1:]):
            with self.assertRaises(u.UpdateError):
                self.s.stage(self.a_rel,io.BytesIO(raw))
            self.assertFalse((self.root/"slots"/"2.6.7").exists())
            self.assertEqual(list((self.root/"scratch").iterdir()),[])
    def test10_allowlist_exact_only(self):
        for rows in ([("../opencode.exe",b"x")],[("opencode.exe",b"x"),("junk",b"x")],
                     [("opencode.exe",b"unsigned")],[("OPENCODE.EXE",b"x")]):
            raw, rel, _, _ = bundle(rows=rows)
            with self.assertRaises(u.UpdateError):
                self.s.stage(rel,io.BytesIO(raw))
        self.assertFalse((self.root/"slots"/"2.6.7").exists())
    def test11_incompatible_canary_cannot_stage(self):
        self.s.canary=lambda p,d,v:u.Proof("2.5.1","1.0",True,True,True,True)
        with self.assertRaisesRegex(u.UpdateError,"canary-not-compatible"):
            self.s.stage(self.a_rel, io.BytesIO(self.a))
        self.assertIsNone(self.s.status()["active"])
        self.assertFalse((self.root/"slots"/"2.6.7").exists())
    def test12_idempotent_stage_no_same_version_overwrite(self):
        self.s.stage(self.a_rel, io.BytesIO(self.a))
        self.s.stage(self.a_rel, io.BytesIO(self.a))
        with self.assertRaisesRegex(u.UpdateError,"immutable-version-conflict"):
            self.s.stage(dataclasses.replace(self.a_rel,release_id=222), io.BytesIO(self.a))
    def test13_activation_rechecks_existing_bytes(self):
        self.s.stage(self.a_rel,io.BytesIO(self.a))
        f = self.root/"slots"/"2.6.7"/"opencode.exe"
        f.write_bytes(b"X"+f.read_bytes()[1:])
        with self.assertRaisesRegex(u.UpdateError,"binary-digest"):
            self.s.activate(self.a_rel, revision=0)
        self.assertIsNone(self.s.status()["active"])
    def test14_activation_rechecks_archive(self):
        self.s.stage(self.a_rel,io.BytesIO(self.a))
        (self.root/"slots"/"2.6.7"/u.ASSET).write_bytes(b"short")
        with self.assertRaisesRegex(u.UpdateError,"unexpected-size"):
            self.s.activate(self.a_rel,revision=0)
    def test15_nonempty_requires_verified_migration(self):
        self.start()
        self.next()
        with self.s.lease() as e:
            (e.profile/"sessions").write_text("older")
        for migrator, err in ((None,"profile-migration-required"), (lambda *a:False, "profile-not-verified"),
                              (lambda *a:True,"profile-empty")):
            with self.assertRaisesRegex(u.UpdateError,err):
                self.s.activate(self.b_rel,revision=1,migrate=migrator)
        self.assertEqual(self.s.status()["active"],"2.6.7")
        with self.s.lease() as e:
            self.assertEqual((e.profile/"sessions").read_text(),"older")
    def test16_rollback_restores_exact_version_and_profile(self):
        self.start()
        self.next()
        with self.s.lease() as e:
            old=e.profile
            (old/"sessions").write_text("A")
        def migrate(src,dst,old_version,new_version):
            self.assertEqual((old_version,new_version),("2.6.7","2.7.0"))
            shutil.copyfile(src/"sessions",dst/"sessions")
            return (dst/"sessions").read_text()=="A"
        out=self.s.activate(self.b_rel,revision=1,migrate=migrate)
        self.assertEqual(out,{"active":"2.7.0","previous":"2.6.7","revision":2})
        with self.s.lease() as e:
            new=e.profile
            self.assertNotEqual(old,new)
            (new/"sessions").write_text("A+B")
        self.s.rollback(revision=2)
        with self.s.lease() as e:
            self.assertEqual(e.profile,old)
            self.assertEqual((old/"sessions").read_text(),"A")
            self.assertEqual((new/"sessions").read_text(),"A+B")
    def test17_lock_blocks_activation_and_rollback_when_running(self):
        self.start()
        self.next()
        with self.s.lease():
            with self.assertRaises(u.Busy):
                self.s.activate(self.b_rel,revision=1)
            with self.assertRaises(u.Busy):
                self.s.rollback(revision=1)
            with self.assertRaises(u.Busy):
                with self.s.lease():
                    pass
        self.s.activate(self.b_rel,revision=1)
    def test18_os_lock_from_second_process(self):
        self.start()
        with self.s.lease():
            c=subprocess.run([sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"--check-lock",str(self.root)],
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=8)
        self.assertEqual(c.returncode,0,c.stderr)
    def test19_stale_revision_and_downgrade(self):
        self.start()
        self.next()
        with self.assertRaisesRegex(u.UpdateError,"stale-revision"):
            self.s.activate(self.b_rel, revision=0)
        self.s.activate(self.b_rel, revision=1)
        with self.assertRaisesRegex(u.UpdateError,"not-newer-use-rollback"):
            self.s.activate(self.a_rel,revision=2)
        with self.assertRaisesRegex(u.UpdateError,"stale-revision"):
            self.s.rollback(revision=1)
    def test20_unclean_host_retains_interlock(self):
        self.start()
        self.next()
        with self.assertRaisesRegex(RuntimeError,"engine-not-drained"):
            with self.s.lease():
                raise RuntimeError("engine-not-drained")
        self.assertTrue((self.root/"running.json").is_file())
        with self.assertRaisesRegex(u.UpdateError,"unclean-run"):
            self.s.activate(self.b_rel,revision=1)
        with self.assertRaisesRegex(u.UpdateError,"unclean-run"):
            with self.s.lease():
                pass
    def test21_atomic_switch_failure_preserves_original(self):
        self.start()
        self.next()
        real=u.atomic
        def fail(path,data):
            if path.name=="active.json":
                raise OSError("simulated-full-disk")
            return real(path,data)
        with patch.object(u,"atomic",fail):
            with self.assertRaisesRegex(OSError,"simulated-full"):
                self.s.activate(self.b_rel,revision=1)
        self.assertEqual(self.s.status(),{"active":"2.6.7","previous":None,"revision":1})
        with self.s.lease() as e:
            self.assertEqual(e.version,"2.6.7")
    def test22_corrupt_or_traversing_state_never_spawns(self):
        self.start()
        p=self.root/"active.json"
        state=json.loads(p.read_bytes())
        state["current"]["profile"]="../escaped"
        p.write_bytes(u.compact(state))
        with self.assertRaisesRegex(u.UpdateError,"selection"):
            self.s.status()
    def test23_stage_during_active_run_is_safe(self):
        self.start()
        with self.s.lease() as live:
            self.next()
            self.assertEqual(live.version,"2.6.7")
            self.assertEqual(self.s.status()["active"],"2.6.7")
        self.s.activate(self.b_rel,revision=1)
    def test24_local_reader_leaves_source_unmodified(self):
        p=Path(self.temp.name)/u.ASSET
        p.write_bytes(self.a)
        self.s.stage_local(self.a_rel,p)
        self.assertEqual(p.read_bytes(),self.a)
    def test25_existing_hardlink_rejected(self):
        self.start()
        p=self.root/"slots"/"2.6.7"/"opencode.exe"
        link=Path(self.temp.name)/"unrelated.bin"
        os.link(p,link)
        with self.assertRaisesRegex(u.UpdateError,"nonstandard-path"):
            with self.s.lease():
                pass
        self.assertTrue(link.is_file())
    def test26_changed_signer_refuses_switch(self):
        self.start()
        self.next()
        self.s.publisher=lambda path:False
        with self.assertRaisesRegex(u.UpdateError,"publisher-not-verified"):
            self.s.activate(self.b_rel,revision=1)
        self.assertEqual(self.s.status()["active"],"2.6.7")
    def test27_no_input_bools_as_release_proof(self):
        with self.assertRaisesRegex(u.UpdateError, "release"):
            self.s.stage({"version":"2.6.7","source_verified":True},io.BytesIO(self.a))
        with self.assertRaisesRegex(u.UpdateError,"archive-size"):
            dataclasses.replace(self.a_rel,size=True)
    def test28_atomic_record_duplicate_keys_rejected(self):
        self.start()
        p=self.root/"active.json"
        p.write_bytes(b'{"revision":1,"revision":3}')
        with self.assertRaisesRegex(u.UpdateError,"duplicate-field"):
            self.s.status()


    @unittest.skipUnless(os.name=="nt","Windows directory-sharing contract")
    def test29_real_windows_scan_handle_can_delay_slot_publish(self):
        import threading
        self.start()
        observed=[]; handles=[]; threads=[]; seen=threading.Event()
        def scanned(exe):
            valid=fixture_sign(exe)
            if exe.parent.name=="bundle":
                # The CRT opens Windows files without FILE_SHARE_DELETE.
                hnd=exe.open('rb')
                handles.append(hnd)
                def release():
                    seen.wait(2)
                    hnd.close()
                t=threading.Thread(target=release)
                t.start(); threads.append(t)
            return valid
        original=Path.rename
        def inspect_rename(path, dest):
            try: return original(path,dest)
            except OSError as exc:
                if path.name=="bundle" and dest.name=="2.7.0":
                    observed.append(getattr(exc,"winerror",None)); seen.set()
                raise
        self.s.publisher=scanned
        try:
            with patch.object(Path,"rename",new=inspect_rename):
                self.next()
        finally:
            seen.set()
            for t in threads: t.join(3)
        self.assertTrue(handles and any(n in (5,32,33) for n in observed),observed)
        self.assertEqual(self.s.status()["active"],"2.6.7")
        self.assertTrue((self.root/"slots"/"2.7.0"/"receipt.json").is_file())

    @unittest.skipUnless(os.name=="nt","Windows sharing error retry")
    def test30_persistent_deny_is_bounded_and_keeps_pointer(self):
        self.start()
        attempts=[]; original=Path.rename
        def deny(path,dest):
            if path.name=="bundle" and dest.name=="2.7.0":
                attempts.append(1); raise OSError(13,"simulated-share-denial",None,32)
            return original(path,dest)
        with patch.object(Path,"rename",new=deny),patch("time.sleep",return_value=None):
            with self.assertRaises(OSError):
                self.next()
        self.assertGreater(len(attempts),1); self.assertLessEqual(len(attempts),8)
        self.assertEqual(self.s.status()["active"],"2.6.7")
        self.assertFalse((self.root/"slots"/"2.7.0").exists())
        self.assertEqual(list((self.root/"scratch").iterdir()),[])

    @unittest.skipUnless(os.name=="nt","Windows sharing error retry")
    def test31_competing_destination_never_replaced(self):
        self.start()
        attempts=[]; original=Path.rename
        def conflict(path,dest):
            if path.name=="bundle" and dest.name=="2.7.0":
                attempts.append(1); dest.mkdir(); (dest/"owner.txt").write_text("concurrent")
                raise OSError(13,"simulated-share-denial",None,5)
            return original(path,dest)
        with patch.object(Path,"rename",new=conflict):
            with self.assertRaises((OSError,u.UpdateError)):
                self.next()
        self.assertEqual(attempts,[1]); self.assertEqual((self.root/"slots"/"2.7.0"/"owner.txt").read_text(),"concurrent")
        self.assertEqual(self.s.status()["active"],"2.6.7")

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--check-lock":
        s=u.UpdateStore(Path(sys.argv[2]),fixture_probe,publisher=fixture_sign)
        try:
            with s.lease():
                pass
        except u.Busy:
            raise SystemExit(0)
        raise SystemExit(1)
    unittest.main(verbosity=2)
