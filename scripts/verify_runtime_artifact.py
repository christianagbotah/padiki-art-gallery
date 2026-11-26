#!/usr/bin/env python3
"""Verify and optionally stage a GitHub-built Padiki runtime package.

Read-only by default. Staging only creates a NEW empty destination. This never
modifies the live application, database, media, secrets, service or rollback.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tarfile
from pathlib import Path, PurePosixPath

FORMAT = "padiki-runtime-v1"
ARCHIVE_PREFIX = "padiki-runtime/"
SOURCE_DIRS = {"gallery", "home", "search", "padiki", "static_collected"}
ROOT_FILES = {"manage.py", "requirements.txt", "scripts/backup.sh"}
REQUIRED = {"manage.py", "requirements.txt", "scripts/backup.sh",
            "static_collected/staticfiles.json"}
MAX_ARCHIVE_BYTES = 400 * 1024 * 1024
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_FILES = 10000


class ArtifactError(ValueError):
    pass


def digest_file(path: Path) -> str:
    hash_ = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            hash_.update(chunk)
    return hash_.hexdigest()


def safe_name(value: str) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    parts = value.split("/")
    if path.is_absolute() or any(
        not part or part in {".", ".."} or part.startswith(".")
        for part in parts
    ):
        return False
    if value in ROOT_FILES:
        return True
    if parts[0] not in SOURCE_DIRS or len(parts) < 2:
        return False
    if "tests" in parts or any(part.startswith("test_") for part in parts):
        return False
    if value.endswith((".pyc", ".pyo", ".pem", ".key", ".dump", ".sqlite3", ".db")):
        return False
    return True


def verify_files(directory: Path, commit: str) -> tuple[Path, dict]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ArtifactError("Expected a 40-character lower-case commit SHA")
    stem = f"padiki-runtime-{commit}"
    archive = directory / f"{stem}.tar.gz"
    checksum = directory / f"{stem}.tar.gz.sha256"
    manifest_file = directory / f"{stem}.manifest.json"

    for path in (archive, checksum, manifest_file):
        if not path.is_file() or path.is_symlink():
            raise ArtifactError(f"Missing or symlinked release asset: {path.name}")
    if archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ArtifactError("Compressed archive exceeds size limit")

    expected_checksum = f"{digest_file(archive)}  {archive.name}\n"
    if checksum.read_text(encoding="utf-8") != expected_checksum:
        raise ArtifactError("Detached archive checksum mismatch")
    detached = manifest_file.read_bytes()
    try:
        manifest = json.loads(detached)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ArtifactError("Invalid detached manifest") from error
    if manifest.get("format") != FORMAT or manifest.get("source_commit") != commit:
        raise ArtifactError("Unexpected manifest format or source commit")
    expected_files = {}
    cumulative = 0
    for item in manifest.get("files", []):
        if not isinstance(item, dict):
            raise ArtifactError("Malformed file entry")
        name, size, sha = item.get("path"), item.get("size"), item.get("sha256")
        if (not safe_name(name) or name in expected_files
                or type(size) is not int or not 0 <= size <= MAX_FILE_BYTES
                or not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha)):
            raise ArtifactError(f"Unsafe or duplicate file entry: {name}")
        expected_files[name] = (size, sha)
        cumulative += size
        if cumulative > MAX_UNPACKED_BYTES or len(expected_files) > MAX_FILES:
            raise ArtifactError("Manifest exceeds archive limits")
    if not REQUIRED.issubset(expected_files):
        raise ArtifactError("Missing mandatory application files")

    seen = set()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.startswith(ARCHIVE_PREFIX):
                raise ArtifactError("Non-file or unexpected archive entry")
            relative = member.name[len(ARCHIVE_PREFIX):]
            if relative in seen:
                raise ArtifactError(f"Duplicate archive member: {relative}")
            seen.add(relative)
            if relative == "MANIFEST.json":
                stream = tar.extractfile(member)
                if stream is None or stream.read(MAX_ARCHIVE_BYTES + 1) != detached:
                    raise ArtifactError("Embedded manifest differs from detached manifest")
                continue
            if relative not in expected_files:
                raise ArtifactError(f"Unexpected archive member: {relative}")
            size, digest = expected_files[relative]
            if member.size != size:
                raise ArtifactError(f"Archive file size mismatch: {relative}")
            stream = tar.extractfile(member)
            if stream is None:
                raise ArtifactError(f"Unreadable archive member: {relative}")
            hash_ = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                hash_.update(block)
            if hash_.hexdigest() != digest:
                raise ArtifactError(f"Archive member checksum mismatch: {relative}")
    if seen != set(expected_files) | {"MANIFEST.json"}:
        raise ArtifactError("Archive is missing files in detached manifest")
    return archive, manifest


def stage(archive: Path, manifest: dict, destination: Path) -> None:
    """Extract only verified members into a newly created staging directory."""
    # Never allow a staging operation into an existing application tree.
    destination.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for item in manifest["files"]:
                relative = item["path"]
                member = tar.getmember(ARCHIVE_PREFIX + relative)
                out = destination.joinpath(*relative.split("/"))
                out.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise ArtifactError(f"Could not stage: {relative}")
                with out.open("xb") as writer:
                    shutil.copyfileobj(source, writer)
                out.chmod(0o755 if relative == "manage.py"
                          or relative.endswith(".sh") else 0o644)
        (destination / "MANIFEST.json").write_text(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    except BaseException:
        shutil.rmtree(destination)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, required=True,
                        help="Directory holding the three downloaded release assets")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--stage-to", type=Path,
                        help="Optional NEW nonexisting isolated target for safe extraction")
    args = parser.parse_args()
    archive, manifest = verify_files(args.dir, args.commit)
    print(f"VERIFIED: {len(manifest['files'])} runtime files, SHA256 and archive safety")
    if args.stage_to:
        stage(archive, manifest, args.stage_to)
        print(f"STAGED: {args.stage_to} (no live app or persistent data touched)")


if __name__ == "__main__":
    main()
