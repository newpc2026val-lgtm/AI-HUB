"""Windows source-only checks; optional --signed migrates only our freshly created offline test session."""
import contextlib, hashlib, json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
# Portable checkout deliberately omits sqlite3 binaries. This optional test-only branch may
# use the exact *already downloaded* public bootstrap archive; it never modifies runtime/bin.
def run_with_pinned(args):
    import subprocess,tarfile
    needparam="--with-pinned"
    i=args.index(needparam)
    if i+1>=len(args):raise SystemExit("Pass the existing pinned Python archive after --with-pinned")
    archive=Path(args[i+1]); remaining=args[:i]+args[i+2:]
    if any(x!="--signed" for x in remaining):raise SystemExit("Unsupported optional test argument")
    if not archive.is_file() or archive.is_symlink() or archive.stat().st_size!=25675175:raise SystemExit("Unexpected archive")
    with archive.open("rb") as fp:
        if hashlib.file_digest(fp,"sha256").hexdigest()!="f081a733b4e7ba0e5e5e12d533b3c795dbef3ecbebf92f0b4202e5329bf7c8ab":
            raise SystemExit("Unexpected archive digest")
    spec={"_sqlite3.pyd":(109568,"32522deacceb37f36d31c5697922907be3275ae0ad9fa8386ab0413d8e7032b5"),
          "sqlite3.dll":(1607680,"9445110a4985c8bbfcacedc9211367d80ea82eaa1adb25fd5765e899da63b0c6")}
    with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-sqlite-fixture-") as tmp:
        with tarfile.open(archive,"r:gz") as ar:
            for name,(n,h) in spec.items():
                member=ar.getmember("python/DLLs/"+name)
                if not member.isfile() or member.size!=n:raise SystemExit("Unexpected component")
                with ar.extractfile(member) as fp:raw=fp.read(n+1)
                if len(raw)!=n or hashlib.sha256(raw).hexdigest()!=h:raise SystemExit("Unexpected component bytes")
                with (Path(tmp)/name).open("xb") as fp:fp.write(raw)
        runner=("import os,sys,runpy; d=sys.argv.pop(1); h=os.add_dll_directory(d); sys.path.insert(0,d); "
                "sys.argv=sys.argv[1:]; runpy.run_path(sys.argv[0],run_name='__main__')")
        return subprocess.run([sys.executable,"-I","-S","-B","-c",runner,tmp,str(Path(__file__).resolve()),*remaining],
                              cwd=ROOT,check=False).returncode
if __name__=="__main__" and "--with-pinned" in sys.argv[1:]:
    raise SystemExit(run_with_pinned(sys.argv[1:]))

from core import engine_migration as m, engine_updates as u
from core.engine_update_control import BOOTSTRAP
SQL=m.sqlite_module()
SIGNED="--signed" in sys.argv
if SIGNED:sys.argv.remove("--signed")
def under(parent,folder,db=False):
    p=parent/folder;p.mkdir(parents=True,exist_ok=True)
    if db:return p/m.DB_SUB
    return p

def schema(conn):
    for name in m.EMPTY:
        conn.execute("CREATE TABLE "+name+" (id TEXT PRIMARY KEY,value TEXT)")
    for name in m.CONTENT:
        if name=="session_v2":conn.execute("CREATE TABLE session_v2(id TEXT PRIMARY KEY,time_busy INTEGER,time_idle INTEGER,title TEXT)")
        else:conn.execute("CREATE TABLE "+name+" (id TEXT PRIMARY KEY,data BLOB)")
    conn.execute("CREATE TABLE kv(key TEXT PRIMARY KEY,value BLOB)")
    conn.execute("CREATE TABLE space(space TEXT,key TEXT,value BLOB)")
    conn.execute("INSERT INTO kv VALUES('project.icon.discovery_version','1')")
    conn.execute("INSERT INTO space VALUES('','epoch','e')")
    conn.execute("INSERT INTO session_v2 VALUES('known',NULL,12,'User draft')")
    conn.execute("INSERT INTO session_message VALUES('message',?)",(b'the original UTF-8/WAL history',))
    return hashlib.sha256(repr(conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()).encode()).hexdigest()
class OptionalRuntime(unittest.TestCase):
    def test01_runtime_without_portable_sqlite_is_inert(self):
        with patch.object(m,"sqlite_module",return_value=None):self.assertIsNone(m.default_for(ROOT))
    def test02_files_outside_managed_store_refused_without_open(self):
        with tempfile.TemporaryDirectory(dir=ROOT/"tests") as t:
            base=Path(t);mig=m.HubProfileMigration(base/"managed",lambda *a:True)
            with self.assertRaisesRegex(u.UpdateError,"profile-migration-required"):
                mig(base/"outside",base/"outside2","2.6.7","2.6.8")
            self.assertFalse((base/"outside2").exists())

    def test22_unknown_native_module_never_imported(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-sqlite-fixture-") as d:
            p=Path(d)/"_sqlite3.pyd";p.write_bytes(b"not a module")
            (Path(d)/"sqlite3.dll").write_bytes(b"not a library")
            with patch("importlib.util.find_spec",return_value=SimpleNamespace(origin=str(p))):
                self.assertIsNone(m.sqlite_module());self.assertIsNone(m.sqlite_module(bundled_only=True))


@unittest.skipUnless(SQL is not None and os.name=="nt","Requires pinned portable SQLite component on Windows")
class Images(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-migration-");self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name);self.managed=self.base/"runtime"/"engines"/"managed"
        self.src=under(self.managed.parent,"hub-workspace-profile")
        self.dst=under(self.managed/"scratch","migration-test/profile/hub-workspace-profile")
        self.srcdb=self.src/m.DB_SUB;self.srcdb.parent.mkdir(parents=True)
        with contextlib.closing(SQL.connect(self.srcdb)) as c:
            self.schema=schema(c);c.commit()
        self.patch=patch.object(m,"SCHEMA_DIGEST",self.schema);self.patch.start();self.addCleanup(self.patch.stop)
        self.seen=[]
        def probe(exe,private,version):
            self.seen.append((exe,private,version))
            self.assertNotEqual(self.dst,private)
            return True
        self.mig=m.HubProfileMigration(self.managed,probe)
    def runit(self):return self.mig(self.src,self.dst,"2.6.7","2.6.7")
    def change(self,sql,args=()):
        with contextlib.closing(SQL.connect(self.srcdb)) as c:c.execute(sql,args);c.commit()
    def nope(self):
        with self.assertRaisesRegex(u.UpdateError,"profile-migration-required"):self.runit()
    def test03_original_byte_exact_disposable_probe(self):
        raw=self.srcdb.read_bytes();self.assertTrue(self.runit());self.assertEqual(self.srcdb.read_bytes(),raw)
        self.assertFalse(self.seen[0][1].exists())
        with m._db(self.dst/m.DB_SUB) as c:
            self.assertEqual(c.execute("SELECT data FROM session_message").fetchone(),(b"the original UTF-8/WAL history",))
        self.assertFalse(list(self.dst.rglob("*.dll")))
    def test04_pending_wal_committed_history_preserved(self):
        alt=self.base/"writer.db";shutil.copyfile(self.srcdb,alt)
        with contextlib.closing(SQL.connect(alt)) as c:
            c.execute("PRAGMA journal_mode=WAL");c.execute("PRAGMA wal_autocheckpoint=0")
            c.execute("INSERT INTO session_v2 VALUES('WAL-only',NULL,35,'new')");c.commit()
            for suff in ("","-wal","-shm"):shutil.copyfile(str(alt)+suff,str(self.srcdb)+suff)
        before={p.name:hashlib.sha256(p.read_bytes()).digest() for p in self.srcdb.parent.iterdir()}
        self.assertTrue(self.runit())
        self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).digest() for p in self.srcdb.parent.iterdir()})
        with m._db(self.dst/m.DB_SUB) as c:self.assertEqual(c.execute("SELECT count(*) FROM session_v2").fetchone(),(2,))
    def test05_populated_secret_tables_refused_before_export(self):
        for tbl in ("account","env_secret","control_account","credential"):
            self.change("INSERT INTO "+tbl+" VALUES('synthetic','never-copy')")
            self.nope();self.assertFalse((self.dst/m.DB_SUB).exists());self.assertFalse(self.seen)
            self.change("DELETE FROM "+tbl)
    def test06_queued_or_running_work_never_resumes(self):
        self.change("INSERT INTO session_inbox VALUES('scheduled','dummy')")
        self.nope();self.assertFalse(self.seen)
        self.change("DELETE FROM session_inbox");self.change("UPDATE session_v2 SET time_busy=77,time_idle=NULL")
        self.nope();self.assertFalse(self.seen)
    def test07_external_or_hidden_profile_file_refused(self):
        f=under(self.src,"XDG_CONFIG_HOME/opencode")/"auth.json";f.write_text("{}");self.nope();self.assertFalse(self.seen)
    def test08_unknown_schema_refused(self):
        self.change("CREATE TABLE new_format (id TEXT)");self.nope();self.assertFalse(self.seen)
    def test09_unknown_kv_or_namespace_refused(self):
        self.change("INSERT INTO kv VALUES('unexpected','field')");self.nope();self.assertFalse(self.seen)
    def test10_public_key_rotation_not_a_profile_migration(self):
        cfg=under(self.src,"XDG_CONFIG_HOME/opencode")/"opencode.json";cfg.write_text('{"mcp":{"demo":{}}}');self.nope()
    def test11_candidate_mutation_detected(self):
        def change(exe,private,version):
            with contextlib.closing(SQL.connect(private/m.DB_SUB)) as c:
                c.execute("UPDATE session_message SET data=?",(b"same ID but wrong text",));c.commit()
            return True
        self.mig.probe=change;self.nope()
    def test12_failed_candidate_probe_refused(self):
        self.mig.probe=lambda *a:False;self.nope();self.assertFalse((self.dst/m.DB_SUB).exists())
    def test13_missing_wal_companion_refused(self):
        Path(str(self.srcdb)+"-wal").write_bytes(b"wrong");self.nope();self.assertFalse(self.seen)
    def test14_arbitrary_generation_and_backward_pair_refused(self):
        with self.assertRaises(u.UpdateError):self.mig(self.src,self.dst,"2.6.7","2.5.0")
        with self.assertRaises(u.UpdateError):self.mig(self.src,self.base/"stray","2.6.7","2.6.7")
    def test15_managed_forward_passes_unchanged_history(self):
        old=under(self.managed/"profiles","g-"+"2"*32)
        shutil.copytree(self.src,old/"hub-workspace-profile")
        self.dst.rmdir()
        self.assertTrue(self.mig(old,self.dst.parent,"2.6.7","2.6.8"))
        self.assertTrue((self.dst/m.DB_SUB).is_file());self.assertEqual(self.seen[0][2],"2.6.8")
    def test16_no_active_share_of_database(self):
        import _winapi
        h=_winapi.CreateFile(str(self.srcdb),0xC0000000,3,0,3,0x80,0)
        try:self.nope();self.assertFalse(self.seen)
        finally:_winapi.CloseHandle(h)
    def test17_deleted_page_marker_does_not_reach_new_generation(self):
        marker="DISPOSABLE-DELETED-MARKER-507069"*40
        with contextlib.closing(SQL.connect(self.srcdb)) as c:
            c.execute("pragma secure_delete=OFF");c.execute("insert into credential values('historical',?)",(marker,))
            c.commit();c.execute("delete from credential");c.commit()
        self.assertIn(marker[:60].encode(),self.srcdb.read_bytes())
        self.assertTrue(self.runit());self.assertNotIn(marker[:60].encode(),(self.dst/m.DB_SUB).read_bytes())

    def test19_verified_forward_then_rollback_preserves_both_chat_histories(self):
        sys.path.insert(0,str(ROOT/"tests"))
        from test_engine_updates import bundle, fixture_probe, fixture_sign
        import io
        store=u.UpdateStore(self.managed,fixture_probe,publisher=fixture_sign)
        raw,a,_,_=bundle("2.6.7");raw2,b,_,_=bundle("2.6.8")
        store.stage(a,io.BytesIO(raw));store.stage(b,io.BytesIO(raw2))
        def initial(dst):
            (dst/"hub-workspace-profile").mkdir()
            return self.mig(self.src,dst/"hub-workspace-profile",a.version,a.version)
        one=store.activate(a,revision=0,initialize=initial)
        with store.lease() as first:
            old=first.profile/"hub-workspace-profile"/m.DB_SUB
            with contextlib.closing(SQL.connect(old)) as c:
                c.execute("INSERT INTO session_message VALUES('second',?)",(b'previous generation history',));c.commit()
        two=store.activate(b,revision=one["revision"],migrate=self.mig)
        with store.lease() as second:
            new=second.profile/"hub-workspace-profile"/m.DB_SUB
            with contextlib.closing(SQL.connect(new)) as c:
                self.assertEqual(c.execute("SELECT count(*) FROM session_message").fetchone(),(2,))
                c.execute("INSERT INTO session_message VALUES('third',?)",(b'newer generation only',));c.commit()
        back=store.rollback(revision=two["revision"]);self.assertEqual(back["active"],a.version)
        with store.lease() as actual:
            self.assertEqual(actual.profile,first.profile)
            with m._db(old) as c:self.assertEqual(c.execute("SELECT count(*) FROM session_message").fetchone(),(2,))
        with m._db(new) as c:self.assertEqual(c.execute("SELECT count(*) FROM session_message").fetchone(),(3,))
    def test20_prior_events_or_code_state_never_replay(self):
        self.change("INSERT INTO event VALUES('event','synthetic')")
        self.nope();self.assertFalse((self.dst/m.DB_SUB).exists())
    def test21_hardlinked_database_never_opened(self):
        os.link(self.srcdb,self.base/"alias.db");self.nope();self.assertFalse(self.seen)


@unittest.skipUnless(SIGNED and SQL is not None and os.name=="nt","Explicit offline signed-engine test")
class Genuine(unittest.TestCase):
    def test18_real_one_session_wal_and_signed_restore(self):
        from core.opencode import SignedOfflineRuntime
        with tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="session-migrate-real-") as tmp:
            app=Path(tmp);managed=app/"runtime/engines/managed"; src=app/"runtime/engines/hub-workspace-profile"
            engine=SignedOfflineRuntime(app);owner=engine.profile;engine.profile=None
            try:
                sid=engine.client.create("Unpublished migration fixture",None,"build",True)["id"]
                self.assertEqual(engine.client.history(sid),[]);base=engine.base
            finally:engine.close()
            try:
                shutil.copytree(base,src)
                db=src/m.DB_SUB;self.assertTrue(Path(str(db)+"-wal").is_file())
                before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in db.parent.iterdir() if p.is_file()}
                store=u.UpdateStore(managed,SignedOfflineRuntime.probe_candidate)
                archive=ROOT/"engines"/"opencode"/"versions"/BOOTSTRAP.version/u.ASSET
                store.stage_local(BOOTSTRAP,archive)
                mig=m.HubProfileMigration(managed,SignedOfflineRuntime.probe_migrated_profile)
                verified=store.activate(BOOTSTRAP,revision=0,initialize=lambda dest:
                    (dest.joinpath("hub-workspace-profile").mkdir() is None
                     and mig(src,dest/"hub-workspace-profile",BOOTSTRAP.version,BOOTSTRAP.version)))
                self.assertEqual(verified["active"],BOOTSTRAP.version)
                with store.lease() as gen:
                    with m._db(gen.profile/"hub-workspace-profile"/m.DB_SUB) as c:
                        self.assertEqual(c.execute("select id from session_v2").fetchall(),[(sid,)])
                self.assertEqual(before,{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in db.parent.iterdir() if p.is_file()})
            finally:owner.cleanup()

if __name__=="__main__":unittest.main(verbosity=2)

