"""Isolated declarative thermal lifecycle. Never opens a device or real driver."""
import json, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core.registry import Registry, ROOT, CAT, THERM_ID, THERM_DEFAULT, manifest, unpack, pack, digest, catalog
from core.thermal import asset, unavailable
class Thermal(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory(prefix="thermal-registry-",dir=ROOT/"tests")
    self.path=Path(self.tmp.name); self.reg=Registry(self.path)
 def tearDown(self):self.tmp.cleanup()
 def act(self,op,**x):
    return self.reg.act(dict(op=op,id=THERM_ID,revision=self.reg.snapshot()["revision"],**x))
 def item(self,r=None):return next(i for i in (r or self.reg.snapshot())["items"] if i["id"]==THERM_ID)
 def equip(self):self.act("install");self.act("enable")
 def test_manifest_and_immutable_package(self):
    data=(CAT/"temperatures-1.0.0.zip").read_bytes();raw=(CAT/"temperatures-1.0.0.json").read_bytes()
    self.assertEqual(unpack(data,digest(data)),raw);self.assertEqual(pack(raw),data)
    item=self.item();self.assertEqual(item["view"]["type"],"temperatures");self.assertNotIn("value",item)
    self.assertEqual(item["permissions"],["module.storage"]);self.assertFalse(item["installed"])
    for field,val in [("permissions",["hardware.read"]),("script","malicious.js"),("id","local.thermal"),("contributes",["root.shell"])]:
        with self.subTest(field=field),self.assertRaises(ValueError):manifest(json.dumps(dict(json.loads(raw),**{field:val})).encode())
 def test_unavailable_never_zero_or_infer(self):
    with patch("socket.socket",side_effect=AssertionError),patch("subprocess.Popen",side_effect=AssertionError):
        sensor=unavailable()
    self.assertIsNone(sensor["source"]);self.assertIsNone(sensor["observedAt"])
    self.assertIsNone(sensor["gpu"]["temperatureC"]);self.assertIsNone(sensor["cpu"]["temperatureC"])
    self.assertEqual(sensor["cpu"]["cores"],[]);self.assertEqual(sensor["status"],"unavailable")
 def test_settings_recovery(self):
    chosen={"unit":"F","refresh":"quick","graph":"hide"}
    with self.assertRaises(ValueError):self.act("thermal-settings",settings=chosen)
    self.equip();self.assertEqual(self.item()["settings"],THERM_DEFAULT)
    self.assertEqual(self.item(self.act("thermal-settings",settings=chosen))["settings"],chosen)
    self.reg=Registry(self.path);self.assertEqual(self.item()["settings"],chosen)
    self.act("disable"); self.assertFalse(self.item()["enabled"])
    with self.assertRaises(ValueError):self.act("thermal-settings",settings=chosen)
    self.act("enable");self.assertEqual(self.item()["settings"],chosen)
 def test_malformed_settings_leave_state_unchanged(self):
    self.equip();s=self.reg.state.read_bytes()
    for bad in [{},dict(THERM_DEFAULT,unit=0),dict(THERM_DEFAULT,refresh="instant"),dict(THERM_DEFAULT,exe="tool")]:
        with self.assertRaises(ValueError):self.act("thermal-settings",settings=bad)
        self.assertEqual(self.reg.state.read_bytes(),s)
    with self.assertRaises(ValueError):self.act("increment")
 def test_remove_preserves_cache_and_settings(self):
    self.equip(); chosen=dict(THERM_DEFAULT,unit="F");self.act("thermal-settings",settings=chosen)
    path=self.reg.path(THERM_ID,"1.0.0");s=path.read_bytes();m=self.item(self.act("uninstall"))
    self.assertFalse(m["enabled"]);self.assertFalse(m["installed"]);self.assertEqual(m["removedVersion"],"1.0.0")
    self.assertEqual(path.read_bytes(),s);self.act("install",targetVersion="1.0.0")
    self.assertFalse(self.item()["enabled"]);self.act("enable");self.assertEqual(self.item()["settings"],chosen)
 def test_new_install_update_rollback_on_new_catalog_revision(self):
    rows=catalog();base=json.loads(rows[THERM_ID]["1.0.0"]);base["version"]="1.0.1"
    rows[THERM_ID]["1.0.1"]=json.dumps(base).encode()
    self.reg=Registry(self.path,catalog_provider=lambda:rows)
    self.equip();self.assertEqual(self.item()["next"],"1.0.1");self.act("update",targetVersion="1.0.1")
    self.assertEqual(self.item()["version"],"1.0.1");self.act("rollback")
    self.assertEqual(self.item()["version"],"1.0.0");self.assertTrue(self.item()["enabled"])
 def test_static_private_routes(self):
    for path in ("host.mjs","thermal.css"):
        contents,mime=asset("/thermal/"+path);self.assertTrue(contents);self.assertTrue(mime.startswith("text/"))
    for path in (None,"/thermal/../registry.py","/thermal/x","/thermal/host.mjs?","/thermal//thermal.css","/thermal/host.mjs/"):
        self.assertIsNone(asset(path))
 def test_host_calls_no_devices_no_network(self):
    code=asset("/thermal/host.mjs")[0].decode("utf8").replace("http://www.w3.org/2000/svg","")
    for tok in ("fetch(","WebSocket(","navigator.","http://","https://api","eval(","setInterval(","child_process"):
        self.assertNotIn(tok,code)
 def test_reserved_local_identity(self):
    folder=self.reg.local/THERM_ID;folder.mkdir();(folder/"module.json").write_bytes((CAT/"temperatures-1.0.0.json").read_bytes())
    self.assertIn("conflict",self.reg.snapshot()["issues"])
 def test_order_with_native_models_and_no_double_if_similarity(self):
    self.equip();r=self.reg.act({"op":"order","id":"","revision":self.reg.snapshot()["revision"],"order":["home","chat","models","modules",THERM_ID]})
    self.assertEqual(r["order"],["home","chat","models","modules",THERM_ID])
if __name__=="__main__":unittest.main(verbosity=2)
