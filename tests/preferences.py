from pathlib import Path
import json, sys, tempfile, unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.registry import Registry, DEFAULT_PREFERENCES
class Preferences(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/"tests",prefix="prefs-");self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.s=Registry(self.root)
    def save(self,prefs,**kw):
        return self.s.act(dict({"op":"preferences","id":"","revision":self.s.snapshot()["revision"],"preferences":prefs},**kw))
    def test_defaults_and_unchanged_migration(self):
        self.assertEqual(self.s.snapshot()["preferences"],DEFAULT_PREFERENCES)
        self.s.act({"op":"install","id":"demo.pulse","revision":0})
        b=self.s.state.read_bytes()
        self.assertEqual(Registry(self.root).snapshot()["preferences"],{"theme":"dark","accent":"blue","language":"uk"})
        self.assertEqual(self.s.state.read_bytes(),b)
    def test_roundtrip_and_revision(self):
        p={"theme":"graphite","accent":"mono","language":"en"}
        self.assertEqual(self.save(p)["preferences"],p)
        self.assertEqual(Registry(self.root).snapshot()["preferences"],p)
        with self.assertRaises(ValueError):self.save(DEFAULT_PREFERENCES,revision=0)
        self.s.act({"op":"install","id":"demo.pulse","revision":1})
        self.assertEqual(self.s.snapshot()["preferences"],p)
    def test_all_allowed_values_and_bad_values(self):
        for k,opts in {"theme":["dark","light","warm","graphite"],"accent":["blue","sky","violet","green","teal","orange","pink","red","mono"],
                       "language":["uk","en"]}.items():
            for v in opts:
                p=dict(DEFAULT_PREFERENCES,**{k:v})
                self.assertEqual(self.save(p)["preferences"],p)
        b=self.s.state.read_bytes()
        for p in (None,{},dict(DEFAULT_PREFERENCES,theme="auto"),dict(DEFAULT_PREFERENCES,accent="custom"),dict(DEFAULT_PREFERENCES,language=["en"]),dict(DEFAULT_PREFERENCES,script="ignored")):
            with self.assertRaises(ValueError):self.save(p)
            self.assertEqual(self.s.state.read_bytes(),b)
        with self.assertRaises(ValueError):self.save(DEFAULT_PREFERENCES,extra=True)
        with self.assertRaises(ValueError):self.save(DEFAULT_PREFERENCES,id="demo.pulse")
if __name__=="__main__":unittest.main(verbosity=2)
