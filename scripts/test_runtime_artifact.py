"""Offline unit tests for GitHub-built, secret-free Padiki release archives."""
from __future__ import annotations

import hashlib
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from build_runtime_artifact import SOURCE_DIRS, build

COMMIT = "a" * 40


class RuntimeArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "checkout"
        self.root.mkdir()
        for directory in SOURCE_DIRS:
            (self.root / directory).mkdir(parents=True)
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "backup.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.root / "manage.py").write_text("print('ok')\n", encoding="utf-8")
        (self.root / "requirements.txt").write_text("Django==5.2.19\n", encoding="utf-8")
        (self.root / "gallery" / "models.py").write_text("class Artwork: pass\n", encoding="utf-8")
        (self.root / "static_collected" / "staticfiles.json").write_text("{}", encoding="utf-8")

    def test_reproducible_checksum_and_allowlist(self):
        # Simulate private customer media, database, keys and tests in checkout.
        (self.root / "media").mkdir()
        (self.root / "media" / "unwatermarked-original.jpg").write_bytes(b"DO-NOT-PUBLISH")
        (self.root / "var").mkdir()
        (self.root / "var" / "production.env").write_text("SECRET", encoding="utf-8")
        (self.root / ".env").write_text("SECRET", encoding="utf-8")
        (self.root / "gallery" / "test_payment.py").write_text("not runtime", encoding="utf-8")
        (self.root / "gallery" / "tests").mkdir()
        (self.root / "gallery" / "tests" / "test_secret.txt").write_text("test", encoding="utf-8")
        (self.root / "gallery" / "__pycache__").mkdir()
        (self.root / "gallery" / "__pycache__" / "models.pyc").write_bytes(b"pyc")
        (self.root / "gallery" / "customer.db").write_text("private", encoding="utf-8")
        (self.root / "gallery" / ".env").write_text("secret", encoding="utf-8")

        first, check, manifest_path = build(self.root, Path(self.temp.name) / "out1", COMMIT)
        second, _, _ = build(self.root, Path(self.temp.name) / "out2", COMMIT)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        actual_hash = hashlib.sha256(first.read_bytes()).hexdigest()
        self.assertEqual(check.read_text(), f"{actual_hash}  {first.name}\n")
        with tarfile.open(first, "r:gz") as archive:
            entries = {member.name for member in archive.getmembers()}
            self.assertIn("padiki-runtime/gallery/models.py", entries)
            self.assertIn("padiki-runtime/static_collected/staticfiles.json", entries)
            self.assertIn("padiki-runtime/scripts/backup.sh", entries)
            self.assertIn("padiki-runtime/MANIFEST.json", entries)
            self.assertFalse(any(
                any(secret in name for secret in (
                    "media/", "var/", ".env", "__pycache__", "/tests/", "/test_",
                    "customer.db", ".git/", ".venv/"))
                for name in entries
            ))
            self.assertTrue(all(member.isfile() for member in archive.getmembers()))
            manifest = json.loads(archive.extractfile("padiki-runtime/MANIFEST.json").read())
        self.assertEqual(manifest, json.loads(manifest_path.read_text()))
        self.assertEqual(manifest["source_commit"], COMMIT)
        self.assertEqual(manifest["format"], "padiki-runtime-v1")

    def test_symlink_source_is_blocked(self):
        target = self.root / "media-original.jpg"
        target.write_bytes(b"secret")
        (self.root / "gallery" / "unsafe.jpg").symlink_to(target)
        with self.assertRaisesRegex(ValueError, "Symlink forbidden"):
            build(self.root, Path(self.temp.name) / "out", COMMIT)

    def test_missing_static_manifest_is_blocked(self):
        (self.root / "static_collected" / "staticfiles.json").unlink()
        with self.assertRaisesRegex(ValueError, "staticfiles.json"):
            build(self.root, Path(self.temp.name) / "out", COMMIT)

    def test_invalid_commit_is_blocked(self):
        with self.assertRaisesRegex(ValueError, "40-hex"):
            build(self.root, Path(self.temp.name) / "out", "master")


if __name__ == "__main__":
    unittest.main()
