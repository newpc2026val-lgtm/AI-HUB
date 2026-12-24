"""Offline regression contracts for the source-only release and reproducible assets."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / (name + ".py"))
    target = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(target)
    return target


audit = module("seed_audit")
assets = module("source_assets")


class ReleaseSource(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hub-release-check-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_safe_source_roundtrip(self):
        text = "local prototype; no profiles\n".encode()
        (self.root / "README.md").write_bytes(text)
        self.assertEqual(audit.read_checked(self.root, "README.md"), text)

    def test_reject_runtime_paths_and_traversal(self):
        for name in ("../outside.py", "runtime/state.json", "a/../b.py", "engines/test.py", "bin/X.py", ".secret", "modules/local/user/code.py"):
            with self.subTest(name=name), self.assertRaises(audit.AuditError):
                audit.reject_path(name)

    def test_binaries_masked_as_source_rejected(self):
        for data in (bytes([255, 254, 253]), b"abc\0def"):
            (self.root / "README.md").write_bytes(data)
            with self.assertRaises(audit.AuditError):
                audit.read_checked(self.root, "README.md")

    def test_opaque_format_refused_even_with_known_bytes(self):
        p = self.root / "x.png"
        p.write_bytes(b"test fixture only")
        audit.FIXED[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
        try:
            with self.assertRaisesRegex(audit.AuditError, "non-source"):
                audit.read_checked(self.root, p.name)
        finally:
            audit.FIXED.pop(p.name)

    def test_markers_are_rejected_without_disclosure(self):
        # Construct synthetic values at runtime. The test never handles any secret.
        cases = [("api" + "_key = '" + "A"*28 + "'"), ("gh"+"p_" + "Z"*28),
                 ("-----BEGIN "+"PRIVATE KEY-----"), ("Bearer "+"D"*28)]
        for marker in cases:
            with self.assertRaises(audit.AuditError) as entry:
                audit.scan_text("test.md", marker.encode())
            self.assertNotIn(marker, str(entry.exception))

    def test_hardlink_is_rejected_without_unlinking_original(self):
        p = self.root / "origin.md"; p.write_bytes(b"source\n")
        link = self.root / "linked.md"
        os.link(p, link)
        with self.assertRaisesRegex(audit.AuditError, "linked file"):
            audit.read_checked(self.root, link.name)
        self.assertEqual(p.read_bytes(), b"source\n")

    def test_declared_paths_and_hashes_are_stable_text(self):
        self.assertEqual(len(audit.PATHS), len(set(v.casefold() for v in audit.PATHS)))
        for item in audit.PATHS:
            audit.reject_path(item)
            self.assertTrue(item in {".gitignore", ".gitattributes"} or Path(item).suffix in audit.TEXT_EXT)
        a = {"x.py": b"a\r\n", "y.md": b"b\n"}
        self.assertEqual(audit.manifest(a), audit.manifest(dict(reversed(list(a.items())))))
        self.assertNotEqual(audit.manifest(a), audit.manifest(dict(a, **{"x.py": b"a\n"})))

    def test_generated_catalog_is_exact_for_each_reviewed_source(self):
        c = self.root / "catalog"; c.mkdir()
        for file in (ROOT / "catalog").glob("*.json"):
            (c / file.name).write_bytes(file.read_bytes())
        assets.catalog(self.root)
        for i, row in enumerate(json.loads((c / "index.json").read_bytes())):
            name = row.get("file", "pulse-" + str(i) + ".zip")
            payload=(c/name).read_bytes()
            self.assertEqual(len(payload),row["size"])
            self.assertEqual(hashlib.sha256(payload).hexdigest(),row["sha256"])
        assets.catalog(self.root)  # identical output is idempotent

    def test_resource_writer_never_overwrites_different_personal_content(self):
        p=self.root / "resource.txt"
        assets.write_new(p,b"first")
        assets.write_new(p,b"first")
        with self.assertRaises((ValueError, FileExistsError, RuntimeError)):
            assets.write_new(p,b"changed")
        self.assertEqual(p.read_bytes(),b"first")


if __name__ == "__main__":
    unittest.main(verbosity=2)
