"""The optional Telegram preview must not read real chats or act on anyone."""
import json, sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.registry import Registry, CAT, TG_ID, manifest, pack, unpack, digest
from core.telegram_preview import asset
class TelegramPreview(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory(prefix="tg-preview-",dir=ROOT/"tests")
    self.path=Path(self.temp.name);self.reg=Registry(self.path)
 def tearDown(self):self.temp.cleanup()
 def row(self,st=None):return next(i for i in (st or self.reg.snapshot())["items"] if i["id"]==TG_ID)
 def runop(self,op):return self.reg.act({"op":op,"id":TG_ID,"revision":self.reg.snapshot()["revision"]})
 def test_package_declarative_and_noprivilege(self):
    raw=(CAT/"telegram-preview-1.0.0.json").read_bytes();z=(CAT/"telegram-preview-1.0.0.zip").read_bytes()
    self.assertEqual(unpack(z,digest(z)),raw);self.assertEqual(pack(raw),z);m=manifest(raw)
    self.assertEqual(m["permissions"],[]);self.assertEqual(m["view"]["type"],"telegram-preview")
    for k,v in (("permissions",["telegram.messages.read"]),("url","not-allowed"),("id","local.tg"),("token","no")):
        with self.assertRaises(ValueError):manifest(json.dumps(dict(m,**{k:v})).encode())
 def test_lifecycle_and_no_saved_text(self):
    self.assertFalse(self.row()["installed"]);self.runop("install")
    self.assertFalse(self.row()["enabled"]);self.runop("enable");self.assertTrue(self.row()["enabled"])
    with self.assertRaises(ValueError):self.runop("increment")
    for forbidden in ("telegram-send","delete-message","read-history","bot-connect"):
        with self.assertRaises(ValueError):self.runop(forbidden)
    self.runop("uninstall");self.assertFalse(self.row()["installed"]);self.assertNotIn("reviewed",self.reg.state.read_text())
 def test_asset_narrow_and_no_external_clients(self):
    with patch("socket.socket",side_effect=AssertionError),patch("subprocess.Popen",side_effect=AssertionError):
        self.assertTrue(asset("/telegram-preview/host.mjs"));self.assertTrue(asset("/telegram-preview/telegram.css"))
        for val in ("../host.mjs","bot-token","ws","host.mjs?x","/host.mjs","telegram.css/","%2e%2e"):
            self.assertIsNone(asset("/telegram-preview/"+val))
    src=asset("/telegram-preview/host.mjs")[0].decode()
    for token in ("fetch(","WebSocket(","wss:","http:","https:","localStorage","sessionStorage","indexedDB","navigator.","document.cookie","innerHTML"):
        self.assertNotIn(token,src)
 def test_native_sections_and_language(self):
    src=asset("/telegram-preview/host.mjs")[0].decode()
    for part in ('sections=["overview","moderation","settings"]','Local preview','Локальний макет','Огляд','Модерація','Налаштування'): 
        self.assertIn(part,src)
 def test_no_persist_or_shadow_from_local(self):
    path=self.reg.local/TG_ID;path.mkdir();(path/"module.json").write_bytes((CAT/"telegram-preview-1.0.0.json").read_bytes())
    self.assertIn("conflict",self.reg.snapshot()["issues"]);self.assertFalse(self.row()["local"])
if __name__=="__main__":unittest.main(verbosity=2)
