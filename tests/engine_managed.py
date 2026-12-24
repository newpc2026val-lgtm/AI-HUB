"""Opt-in; official locally present ZIP -> disposable managed slot; never selects an installed slot."""
from pathlib import Path
import json
import os
import sys
import tempfile
import shutil
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from core.chat import Bridge, _store_readonly
from core.engine_updates import Release, Busy, UpdateError
from core.opencode import SignedOfflineRuntime, EngineError
SIGNED="--signed" in sys.argv
if SIGNED:sys.argv.remove("--signed")

class Managed(unittest.TestCase):
    def test_guard_while_working_or_uncertain(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-update-gate-") as tmp:
            b=Bridge(Path(tmp))
            with b.update_idle_guard():pass
            b.request(dict(op="connect",engine="synthetic"))
            with self.assertRaises(Busy), b.update_idle_guard(): pass
            b.request(dict(op="disconnect"))
            b._shutdown_uncertain=True
            with self.assertRaises(Busy),b.update_idle_guard():pass
            b.close()

    def test_reject_non_managed_candidate(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-scope-") as tmp:
            with self.assertRaisesRegex(EngineError,"canary-scope"):
                SignedOfflineRuntime.probe_candidate(ROOT/"bin/python.exe",Path(tmp),"2.6.7")

    @unittest.skipUnless(SIGNED,"explicit 405 MB temporary staged bundle")
    def test_full_staged_signed_lifecycle(self):
        rel=Release("2.6.7",131273528,"f0714eb89b2dc8390b75f1a739f7ac6bd1a873b046db6673672dd9d8d939f1c2",
             "142712108dee1656fab04c27aa0aa8602b70a017d12125b7392b04d5f6398ff6",492599242)
        archive=ROOT/"engines/opencode/versions/2.6.7/opencode-windows-x64.zip"
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-managed-real-") as tmp:
            root=Path(tmp)
            st=_store_readonly(root)
            self.assertIsNone(st.status()["active"])
            self.assertEqual(st.stage_local(rel,archive),rel.version)
            self.assertIsNone(st.status()["active"])
            self.assertEqual(st.activate(rel,revision=0)["active"],rel.version)
            b=Bridge(root)
            try:
                status=b.request(dict(op="connect",engine="opencode-offline"))
                self.assertEqual(status["serviceVersion"],rel.version)
                self.assertTrue(status["connected"])
                self.assertTrue(status["catalog"]["agents"])
                self.assertTrue((st.root/"running.json").is_file())
                with self.assertRaises(Busy), st.lease():pass
                with self.assertRaises(Busy), b.update_idle_guard():pass
            finally:
                b.close()
            self.assertFalse((st.root/"running.json").exists())
            # This is an OWNED disposable profile with exactly one synthetic empty session,
            # no provider/auth. Copy the stopped DB plus any remaining SQLite WAL/SHM only.
            with tempfile.TemporaryDirectory(dir=st.root/"scratch",prefix="migration-check-") as mig:
                dest=Path(mig)/"profile/hub-workspace-profile";dest.mkdir(parents=True)
                e=SignedOfflineRuntime(root)
                try:
                    sid=e.client.create("Migration sample",None,"build",True)["id"]
                    self.assertEqual(e.client.session(sid)["data"]["title"],"Migration sample")
                    e.proc.close()
                    rel_db=Path("XDG_DATA_HOME/opencode")
                    target=dest/rel_db;target.mkdir(parents=True)
                    for name in ("opencode.db","opencode.db-wal","opencode.db-shm"):
                        source=e.base/rel_db/name
                        if source.is_file():shutil.copyfile(source,target/name)
                    self.assertTrue((target/"opencode.db").is_file())
                finally:e.close()
                self.assertTrue(SignedOfflineRuntime.probe_migrated_profile(
                    st.root/"slots"/rel.version/"opencode.exe",dest,rel.version))
            self.assertFalse((st.root/"running.json").exists())
            self.assertFalse(list((st.root/"scratch").iterdir()))
            self.assertEqual(st.status()["active"],rel.version)
            print("Genuine ZIP: verified + staged + clean canary + test-only activation + leased service + clean exit; production selector untouched.",flush=True)

if __name__=="__main__":unittest.main(verbosity=2)
