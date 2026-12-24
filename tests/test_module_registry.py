"""Offline registry tests: the real module logic, isolated profile and declarative fixtures."""
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_system" / "hub"))
from hub_modules import BUILTINS, ModuleRegistry, ModuleError, validate_local_manifest


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="modules-qa-", dir=ROOT / "tests")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "hub"
        shutil.copytree(ROOT / "_system" / "modules", self.root / "_system" / "modules")
        self.state = self.root / "fake-profile"
        self.local = self.root / "Modules" / "local"
        self.local.mkdir(parents=True)
        self.example = json.loads((ROOT / "docs" / "examples" / "local-focus-panel.json").read_text(encoding="utf-8"))
        self.registry = ModuleRegistry(self.root, state_dir=self.state)

    def manifest(self, obj=None):
        obj = copy.deepcopy(self.example if obj is None else obj)
        path = self.local / obj["id"] / "module.json"
        path.parent.mkdir(exist_ok=True)
        raw = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        path.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def row(self, mid="local.focus-panel", registry=None):
        return next(row for row in (registry or self.registry).snapshot()["modules"] if row["id"] == mid)

    def act(self, op, mid="local.focus-panel", registry=None, **fields):
        registry = registry or self.registry
        return registry.act({"op": op, "id": mid, "revision": registry.snapshot()["revision"], **fields})

    def install(self, digest, version="1.0.0"):
        return self.act("install", targetVersion=version, manifestHash=digest)

    def test_legacy_first_launch_preserves_all_enabled_without_write(self):
        snap = self.registry.snapshot()
        self.assertEqual(set(BUILTINS), {m["id"] for m in snap["modules"]})
        self.assertTrue(all(m["enabled"] and m["installed"] and m["source"] == "builtin" for m in snap["modules"]))
        self.assertFalse(self.state.exists())
        self.assertEqual(snap["revision"], 0)
        self.assertTrue(self.registry.enabled("hub.temperatures"))
        self.assertFalse(self.registry.enabled("hub.unknown"))

    def test_disable_remove_install_preserves_original_code_and_other_modules(self):
        original = (self.root / "_system/modules/builtin/hub.temperatures/module.json").read_bytes()
        self.act("disable", "hub.temperatures")
        self.assertFalse(self.registry.enabled("hub.temperatures"))
        self.assertTrue(self.registry.enabled("hub.telegram"))
        self.act("enable", "hub.temperatures")
        self.assertTrue(self.registry.enabled("hub.temperatures"))
        self.act("uninstall", "hub.temperatures")
        self.assertFalse(self.row("hub.temperatures")["installed"])
        self.assertTrue(self.registry.enabled("hub.mistralember"))
        other = ModuleRegistry(self.root, state_dir=self.root / "different-profile")
        self.assertTrue(other.enabled("hub.temperatures"))
        self.assertFalse(ModuleRegistry(self.root, state_dir=self.state).enabled("hub.temperatures"))
        self.act("install", "hub.temperatures")
        self.assertTrue(self.registry.enabled("hub.temperatures"))
        self.assertEqual((self.root / "_system/modules/builtin/hub.temperatures/module.json").read_bytes(), original)

    def test_stale_revision_cannot_overwrite_two_mutations(self):
        self.act("disable", "hub.telegram")
        with self.assertRaises(ModuleError) as err:
            self.registry.act({"op":"disable","id":"hub.skyline","revision":0})
        self.assertEqual(err.exception.status, 409)
        self.assertTrue(self.registry.enabled("hub.skyline"))
        self.assertEqual(self.registry.snapshot()["revision"], 1)

    def test_local_explicit_install_and_persistent_settings(self):
        digest = self.manifest()
        row = self.row()
        self.assertFalse(row["installed"] or row["enabled"])
        self.assertEqual(row["actions"], ["install"])
        with self.assertRaises(ModuleError):
            self.install("0" * 64)
        self.assertFalse(self.state.exists())
        self.install(digest)
        self.assertEqual(self.row()["routes"], ["/module/local.focus-panel"])
        self.assertTrue(self.registry.enabled("local.focus-panel"))
        self.act("setting", manifestHash=digest, field="quiet", value=True)
        self.act("setting", manifestHash=digest, field="pace", value="fast")
        self.assertEqual(self.row()["settings"], {"quiet":True,"pace":"fast"})
        again = ModuleRegistry(self.root, state_dir=self.state)
        self.assertEqual(again.snapshot(), self.registry.snapshot())
        self.act("disable")
        self.assertFalse(self.registry.enabled("local.focus-panel"))
        with self.assertRaises(ModuleError):
            self.act("setting", manifestHash=digest, field="quiet", value=False)
        self.act("enable", manifestHash=digest)
        self.act("uninstall")
        self.assertFalse(self.row()["installed"])
        self.assertTrue((self.local / "local.focus-panel/module.json").is_file())
        self.install(digest)
        self.assertEqual(self.row()["settings"], {"quiet":True,"pace":"fast"})

    def test_version_update_rollback_and_settings_migration(self):
        digest = self.manifest()
        self.install(digest)
        self.act("setting", manifestHash=digest, field="quiet", value=True)
        second = copy.deepcopy(self.example)
        second["version"] = "1.1.0"
        second["title"]["en"] = "Updated focus"
        digest2 = self.manifest(second)
        row = self.row()
        self.assertEqual(row["installedVersion"], "1.0.0")
        self.assertEqual(row["availableVersion"], "1.1.0")
        self.assertTrue(row["updateAvailable"])
        self.act("update", targetVersion="1.1.0", manifestHash=digest2)
        self.assertEqual(self.row()["title"]["en"], "Updated focus")
        self.assertTrue(self.row()["settings"]["quiet"])
        self.assertEqual(self.row()["previousVersion"], "1.0.0")
        self.act("rollback", targetVersion="1.0.0", manifestHash=digest)
        self.assertEqual(self.row()["installedVersion"], "1.0.0")
        self.assertTrue(self.row()["settings"]["quiet"])
        self.assertEqual(self.row()["title"]["en"], self.example["title"]["en"])

    def test_same_version_edit_does_not_replace_approved_current(self):
        digest = self.manifest()
        self.install(digest)
        self.act("disable")
        modified = copy.deepcopy(self.example)
        modified["title"]["en"] = "Unapproved"
        fresh = self.manifest(modified)
        self.assertNotEqual(digest, fresh)
        self.assertIn("local.focus-panel", self.registry.snapshot()["rejected"])
        self.assertEqual(self.row()["title"]["en"], self.example["title"]["en"])
        with self.assertRaises(ModuleError):
            self.act("enable", manifestHash=fresh)
        self.act("enable", manifestHash=digest)
        self.assertEqual(self.row()["title"]["en"], self.example["title"]["en"])

    def test_two_local_modules_isolated_and_text_rendered_as_data(self):
        a = self.manifest()
        bobj = copy.deepcopy(self.example)
        bobj["id"] = "local.second"
        bobj["panel"]["fields"][0]["text"]["en"] = "<script>alert(1)</script>"
        b = self.manifest(bobj)
        self.install(a)
        self.act("install", "local.second", targetVersion="1.0.0", manifestHash=b)
        self.act("setting", manifestHash=a, field="quiet", value=True)
        self.assertFalse(self.row("local.second")["settings"]["quiet"])
        self.assertEqual(self.row("local.second")["panel"]["fields"][0]["text"]["en"], "<script>alert(1)</script>")
        with self.assertRaises(ModuleError):
            self.act("setting", "local.second", manifestHash=a, field="quiet", value=True)

    def test_wrong_setting_and_payload_not_persisted(self):
        digest = self.manifest()
        self.install(digest)
        before = self.registry.state_path.read_bytes()
        for params in ({"field":"quiet","value":1}, {"field":"pace","value":"bogus"}, {"field":"guide","value":"x"}):
            with self.assertRaises(ModuleError):
                self.act("setting", manifestHash=digest, **params)
        with self.assertRaises(ModuleError):
            self.act("disable", field="quiet")
        self.assertEqual(before, self.registry.state_path.read_bytes())

    def test_strict_manifest_schema_rejects_executable_or_unknown_permissions(self):
        for field, value in (("js", "evil.js"), ("css", "evil.css"), ("apiVersion", True),
                             ("permissions", ["filesystem.all"]), ("id", "hub.temperatures"),
                             ("version", "../1.0.0"), ("home", "true")):
            obj = copy.deepcopy(self.example)
            obj[field] = value
            with self.subTest(field=field), self.assertRaises(ModuleError):
                validate_local_manifest(json.dumps(obj).encode())
        obj = copy.deepcopy(self.example)
        obj["panel"]["fields"][1]["default"] = 1
        with self.assertRaises(ModuleError):
            validate_local_manifest(json.dumps(obj).encode())
        obj = copy.deepcopy(self.example)
        obj["permissions"] = []
        with self.assertRaises(ModuleError):
            validate_local_manifest(json.dumps(obj).encode())
        with self.assertRaises(ModuleError):
            validate_local_manifest(b'{"id":"local.fake","id":"local.real"}')
        with self.assertRaises(ModuleError):
            validate_local_manifest(b"\xff" * 10)

    def test_wrong_folder_and_hardlink_are_rejected_without_reading_link(self):
        bad = self.local / "local.other"
        bad.mkdir()
        (bad / "module.json").write_text(json.dumps(self.example), encoding="utf-8")
        linked = self.local / "local.focus-panel"
        linked.mkdir()
        source = Path(self.temp.name) / "source.json"
        source.write_text(json.dumps(self.example), encoding="utf-8")
        try:
            os.link(source, linked / "module.json")
        except OSError:
            self.skipTest("Hardlinks unsupported")
        self.assertEqual(set(self.registry.snapshot()["rejected"]), {"local.other","local.focus-panel"})
        self.assertFalse(self.registry.enabled("local.focus-panel"))
        self.assertEqual(len(self.registry.snapshot()["modules"]), len(BUILTINS))

    def test_cached_exact_remote_manifest_explicit_approval(self):
        obj = copy.deepcopy(self.example)
        obj["id"] = "local.remote"
        raw = json.dumps(obj).encode()
        path = self.root / "Modules/catalog/local.remote/1.0.0/module.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        row = {"id":"local.remote","version":"1.0.0","sha256":hashlib.sha256(raw).hexdigest(),
               "commit":"0" * 40,"path":str(path)}
        remote = ModuleRegistry(self.root,state_dir=self.state,catalog_provider=lambda:[row])
        self.assertEqual(self.row("local.remote",remote)["source"], "github")
        self.assertFalse(remote.enabled("local.remote"))
        self.act("install", "local.remote", registry=remote, targetVersion="1.0.0", manifestHash=row["sha256"])
        self.assertTrue(remote.enabled("local.remote"))
        path.write_bytes(b"{}")
        self.assertEqual(self.row("local.remote",remote)["title"], obj["title"])
        self.assertIn("local.remote", remote.snapshot()["rejected"])

    def test_conflicting_cached_version_is_not_offered(self):
        localhash = self.manifest()
        obj = copy.deepcopy(self.example)
        obj["title"]["en"] = "Different"
        raw = json.dumps(obj).encode()
        path = self.root / "Modules/catalog/local.focus-panel/1.0.0/module.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        remote = ModuleRegistry(self.root,state_dir=self.state,catalog_provider=lambda:[
            {"id":"local.focus-panel","version":"1.0.0","sha256":hashlib.sha256(raw).hexdigest(),"path":str(path)}])
        self.assertEqual(set(remote.snapshot()["rejected"]), {"local.focus-panel"})
        with self.assertRaises(ModuleError):
            self.act("install",registry=remote,targetVersion="1.0.0",manifestHash=localhash)

    def test_corrupt_state_does_not_reset_to_enabled_or_write(self):
        self.state.mkdir()
        self.registry.state_path.write_bytes(b"invalid")
        with self.assertRaises(ModuleError):
            self.registry.enabled("hub.temperatures")
        with self.assertRaises(ModuleError):
            self.registry.snapshot()
        self.assertEqual(self.registry.state_path.read_bytes(), b"invalid")

    def test_builtin_manifest_tamper_rejected(self):
        path = self.root / "_system/modules/builtin/hub.temperatures/module.json"
        obj = json.loads(path.read_text(encoding="utf-8"))
        obj["routes"] = ["/settings"]
        path.write_text(json.dumps(obj), encoding="utf-8")
        with self.assertRaises(ModuleError):
            ModuleRegistry(self.root,state_dir=self.state)



    def test_builtin_mapping_and_legacy_data_not_deleted(self):
        for mid, metadata in BUILTINS.items():
            binding = metadata["binding"]
            for path in binding["sourcePaths"]:
                self.assertTrue((ROOT / path).exists(), path)
            self.assertTrue(binding["adapter"])
            self.assertTrue(binding["entrypoints"])
        # Independent synthetic existing data, not a scan of real configuration.
        sentinels = [
            self.root / "_system" / "data" / "fake-hardware.json",
            self.root / "_system" / "data" / "fake-bot.json",
            self.root / "Agents" / "fake-history.json",
            self.root / "Modules" / "local" / "README.txt",
        ]
        for i, f in enumerate(sentinels):
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_bytes(("fixture:" + str(i)).encode())
        before = {f:hashlib.sha256(f.read_bytes()).hexdigest() for f in sentinels}
        for mid in BUILTINS:
            self.act("disable", mid)
            self.act("uninstall", mid)
            self.assertFalse(self.registry.enabled(mid))
            self.act("install", mid)
        self.assertEqual(before, {f:hashlib.sha256(f.read_bytes()).hexdigest() for f in sentinels})

    def test_failed_atomic_replace_preserves_last_state(self):
        from unittest.mock import patch
        self.act("disable", "hub.skyline")
        before = self.registry.state_path.read_bytes()
        with patch("hub_modules.os.replace", side_effect=OSError("synthetic disk failure")):
            with self.assertRaises(OSError):
                self.act("disable", "hub.telegram")
        self.assertTrue(self.registry.enabled("hub.telegram"))
        self.assertFalse(self.registry.enabled("hub.skyline"))
        self.assertEqual(before, self.registry.state_path.read_bytes())
        self.assertEqual(list(self.state.glob(".modules-state-*.tmp")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
