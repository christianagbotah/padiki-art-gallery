#!/usr/bin/env python3
"""Build an allowlisted, deterministic Padiki runtime archive off the VPS.

The archive intentionally excludes persistent media, PostgreSQL data, backups,
virtualenvs, Git history, secrets and locally generated deployment state.
It is NOT a backup and must not be extracted over live persistent directories.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import stat
import tarfile
from pathlib import Path

SOURCE_DIRS = ("gallery", "home", "search", "padiki", "static_collected")
SOURCE_FILES = ("manage.py", "requirements.txt", "scripts/backup.sh")
REQUIRED = ("manage.py", "requirements.txt", "scripts/backup.sh", "static_collected/staticfiles.json")
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git"}
BLOCKED_SUFFIXES = (".pyc", ".pyo", ".db", ".sqlite3", ".pem", ".key", ".dump", ".log")
MAX_FILE_SIZE = 100 * 1024 * 1024
MAX_TOTAL_SIZE = 300 * 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inventory(root: Path) -> list[tuple[str, Path]]:
    """Use only explicit application inputs; never walk the server's var/media."""
    selected: list[tuple[str, Path]] = []
    total = 0
    for required in REQUIRED:
        target = root / required
        if not target.is_file() or target.is_symlink():
            raise ValueError(f"Missing or unsafe required runtime file: {required}")
    for name in (*SOURCE_DIRS, *SOURCE_FILES):
        base = root / name
        if base.is_symlink():
            raise ValueError(f"Symlinked source root forbidden: {name}")
        if not base.exists():
            raise ValueError(f"Required source not found: {name}")
        paths = (base.rglob("*") if base.is_dir() else (base,))
        for path in paths:
            relative = path.relative_to(root)
            if path.is_symlink():
                raise ValueError(f"Symlink forbidden in runtime source: {relative}")
            if path.is_dir():
                continue
            if not path.is_file() or not stat.S_ISREG(path.stat().st_mode):
                raise ValueError(f"Non-regular source file forbidden: {relative}")
            if (any(part.startswith(".") or part in SKIP_PARTS for part in relative.parts)
                    or path.name.startswith("test_") or path.name == "tests.py"\n                    or "tests" in relative.parts or path.suffix.lower() in BLOCKED_SUFFIXES
                    or path.name.endswith(("~", ".bak", ".swp"))):
                continue
            size = path.stat().st_size
            if size > MAX_FILE_SIZE:
                raise ValueError(f"Oversized runtime file: {relative}")
            total += size
            if total > MAX_TOTAL_SIZE:
                raise ValueError("Runtime exceeds maximum expected source size")
            selected.append((relative.as_posix(), path))
    if not any(name.startswith("static_collected/") for name, _ in selected):
        raise ValueError("Static files must be collected before packaging")
    return sorted(selected, key=lambda entry: entry[0])


def build(root: Path, output_dir: Path, commit: str) -> tuple[Path, Path, Path]:
    if not re.fullmatch(r"[a-fA-F0-9]{40}", commit):
        raise ValueError("The source commit must be an exact 40-hex SHA")
    sources = inventory(root)
    manifest = {
        "format": "padiki-runtime-v1",
        "source_commit": commit.lower(),
        "persistent_paths_not_included": ["var/", "media/", ".env", ".venv/", ".git/"],
        "files": [
            {"path": name, "size": path.stat().st_size, "sha256": sha256_file(path)}
            for name, path in sources
        ],
    }
    manifest_bytes = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"padiki-runtime-{commit.lower()}"
    archive = output_dir / f"{stem}.tar.gz"
    checksum = output_dir / f"{stem}.tar.gz.sha256"
    manifest_file = output_dir / f"{stem}.manifest.json"

    def add_file(tar: tarfile.TarFile, name: str, stream, size: int, executable: bool = False):
        info = tarfile.TarInfo(f"padiki-runtime/{name}")
        info.size = size
        info.mtime = 0
        info.mode = 0o755 if executable else 0o644
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        tar.addfile(info, stream)

    with archive.open("wb") as destination:
        with gzip.GzipFile(filename="", mode="wb", fileobj=destination, mtime=0, compresslevel=9) as zipped:
            with tarfile.open(fileobj=zipped, mode="w", format=tarfile.GNU_FORMAT) as tar:
                add_file(tar, "MANIFEST.json", io.BytesIO(manifest_bytes), len(manifest_bytes))
                for name, path in sources:
                    with path.open("rb") as stream:
                        add_file(tar, name, stream, path.stat().st_size,
                                 executable=name == "manage.py" or name.endswith(".sh"))
    manifest_file.write_bytes(manifest_bytes)
    checksum.write_text(f"{sha256_file(archive)}  {archive.name}\n", encoding="utf-8")
    print(f"Packaged {len(sources)} allowlisted files from {commit.lower()}")
    print(f"Archive: {archive}")
    print(f"SHA256: {checksum}")
    return archive, checksum, manifest_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--output-dir", type=Path, default=Path("dist"))
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    build(args.root.resolve(), args.output_dir.resolve(), args.commit)


if __name__ == "__main__":
    main()
