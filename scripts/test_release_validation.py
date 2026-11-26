"""Offline validation tests for GitHub release packages and wheelhouse."""
from __future__ import annotations

import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from build_runtime_artifact import SOURCE_DIRS, build
from package_wheels import package
from verify_runtime_artifact import (ArtifactError, stage, stage_wheels,
                                     verify_files, verify_wheelhouse)

COMMIT = "b" * 40


class VerifiedReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.src = self.base / "checkout"
        self.src.mkdir()
        for name in SOURCE_DIRS:
            (self.src / name).mkdir()
        (self.src / "scripts").mkdir()
        (self.src / "scripts/backup.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.src / "manage.py").write_text("print('hello')\n", encoding="utf-8")
        (self.src / "requirements.txt").write_text("Django==5.2.19\n", encoding="utf-8")
        (self.src / "static_collected/staticfiles.json").write_text("{}", encoding="utf-8")
        (self.src / "gallery/models.py").write_text("APP", encoding="utf-8")
        self.out = self.base / "out"
        self.archive, self.checksum, self.manifest = build(self.src, self.out, COMMIT)

    def test_verify_and_stage_to_new_directory_only(self):
        archive, manifest = verify_files(self.out, COMMIT)
        self.assertEqual(archive, self.archive)
        target = self.base / "isolated"
        stage(archive, manifest, target)
        self.assertEqual((target / "gallery/models.py").read_text(), "APP")
        self.assertTrue((target / "MANIFEST.json").is_file())
        with self.assertRaises(FileExistsError):
            stage(archive, manifest, target)

    def test_corrupted_checksum_is_rejected(self):
        self.checksum.write_text("0" * 64 + "  " + self.archive.name + "\n")
        with self.assertRaisesRegex(ArtifactError, "checksum"):
            verify_files(self.out, COMMIT)

    def test_manifest_mismatch_is_rejected(self):
        data = json.loads(self.manifest.read_text())
        data["source_commit"] = "c" * 40
        self.manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ArtifactError, "commit"):
            verify_files(self.out, COMMIT)

    def test_archive_path_traversal_is_rejected_even_with_matching_checksum(self):
        evil = self.base / "evil.tar.gz"
        with tarfile.open(self.archive, "r:gz") as source:
            with tarfile.open(evil, "w:gz") as destination:
                for member in source:
                    with source.extractfile(member) as stream:
                        destination.addfile(member, stream)
                data = b"forbidden"
                info = tarfile.TarInfo("padiki-runtime/../var/production.env")
                info.size = len(data)
                destination.addfile(info, io.BytesIO(data))
        self.archive.write_bytes(evil.read_bytes())
        self.checksum.write_text(
            hashlib.sha256(self.archive.read_bytes()).hexdigest()
            + "  " + self.archive.name + "\n"
        )
        with self.assertRaisesRegex(ArtifactError, "Unexpected archive member"):
            verify_files(self.out, COMMIT)


class OfflineWheelhouseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wheels = self.root / "wheels"
        self.wheels.mkdir()
        self.requirements = self.root / "requirements.txt"
        self.requirements.write_text("test-package==1.0\n", encoding="utf-8")
        (self.wheels / "test_package-1.0-py3-none-any.whl").write_bytes(b"wheel contents")

    def test_wheel_manifest_and_archive_are_deterministic(self):
        a, check, manifest = package(self.wheels, self.requirements, self.root / "a", COMMIT)
        b, _, _ = package(self.wheels, self.requirements, self.root / "b", COMMIT)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(check.read_text().split()[0],
                         hashlib.sha256(a.read_bytes()).hexdigest())
        data = json.loads(manifest.read_text())
        self.assertEqual(data["requirements_sha256"],
                         hashlib.sha256(self.requirements.read_bytes()).hexdigest())
        self.assertEqual(len(data["wheels"]), 1)
        verified, info = verify_wheelhouse(
            self.root / "a", COMMIT,
            hashlib.sha256(self.requirements.read_bytes()).hexdigest(),
        )
        self.assertEqual(verified, a)
        staged = self.root / "verified-wheels"
        stage_wheels(verified, info, staged)
        self.assertEqual((staged / "wheels/test_package-1.0-py3-none-any.whl").read_bytes(),
                         b"wheel contents")
        with tarfile.open(a) as archive:
            members = {member.name for member in archive.getmembers()}
        self.assertEqual(members, {
            "padiki-wheels/MANIFEST.json",
            "padiki-wheels/requirements.txt",
            "padiki-wheels/wheels/test_package-1.0-py3-none-any.whl",
        })

    def test_cross_release_requirements_mismatch_is_rejected(self):
        package(self.wheels, self.requirements, self.root / "out", COMMIT)
        with self.assertRaisesRegex(ArtifactError, "requirements mismatch"):
            verify_wheelhouse(self.root / "out", COMMIT, "0" * 64)

    def test_wheel_archive_injection_is_rejected_even_with_matching_checksum(self):
        path, checksum, manifest = package(
            self.wheels, self.requirements, self.root / "out", COMMIT
        )
        forged = self.root / "forged.tar.gz"
        with tarfile.open(path) as existing:
            with tarfile.open(forged, "w:gz") as modified:
                for member in existing:
                    with existing.extractfile(member) as stream:
                        modified.addfile(member, stream)
                data = b"evil"
                unexpected = tarfile.TarInfo("padiki-wheels/wheels/../../production.env")
                unexpected.size = len(data)
                modified.addfile(unexpected, io.BytesIO(data))
        path.write_bytes(forged.read_bytes())
        checksum.write_text(
            hashlib.sha256(path.read_bytes()).hexdigest()
            + "  " + path.name + "\\n"
        )
        with self.assertRaisesRegex(ArtifactError, "Untrusted wheel archive member"):
            verify_wheelhouse(
                self.root / "out", COMMIT,
                hashlib.sha256(self.requirements.read_bytes()).hexdigest(),
            )

    def test_nonwheel_data_and_symlinks_are_rejected(self):
        (self.wheels / ".env").write_text("PRIVATE")
        with self.assertRaisesRegex(ValueError, "unsafe"):
            package(self.wheels, self.requirements, self.root / "out", COMMIT)
        (self.wheels / ".env").unlink()
        (self.wheels / "linked.whl").symlink_to(self.requirements)
        with self.assertRaisesRegex(ValueError, "unsafe"):
            package(self.wheels, self.requirements, self.root / "out", COMMIT)


if __name__ == "__main__":
    unittest.main()
