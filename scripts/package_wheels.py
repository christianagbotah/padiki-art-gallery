#!/usr/bin/env python3
"""Package pre-resolved Linux Python 3.11 wheels on GitHub, never on the VPS.

Download wheels using pip --only-binary=:all: before running this script.
The result is an offline dependency bundle with a per-wheel SHA256 manifest.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def package(wheels_dir: Path, requirements: Path, output_dir: Path,
            commit: str) -> tuple[Path, Path, Path]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Commit must be a 40-character lowercase SHA")
    if not wheels_dir.is_dir() or wheels_dir.is_symlink():
        raise ValueError("Wheel source directory missing or symlinked")
    if not requirements.is_file() or requirements.is_symlink():
        raise ValueError("Requirements file missing or symlinked")
    wheel_files = sorted(wheels_dir.iterdir(), key=lambda item: item.name)
    if not wheel_files:
        raise ValueError("An empty wheelhouse cannot be released")
    total = 0
    details = []
    for item in wheel_files:
        if (item.is_symlink() or not item.is_file()
                or not re.fullmatch(r"[A-Za-z0-9_.+\-]+\.whl", item.name)):
            raise ValueError(f"Unexpected or unsafe wheelhouse member: {item.name}")
        size = item.stat().st_size
        total += size
        if size > 120 * 1024 * 1024 or total > 400 * 1024 * 1024:
            raise ValueError("Wheelhouse exceeds safe size limits")
        details.append({"name": item.name, "sha256": sha(item), "size": size})

    manifest = {
        "format": "padiki-linux-py311-wheelhouse-v1",
        "source_commit": commit,
        "python": "3.11",
        "target": "linux-x86_64",
        "requirements_sha256": sha(requirements),
        "wheels": details,
    }
    manifest_bytes = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"padiki-wheels-{commit}-py311-linux_x86_64"
    archive = output_dir / f"{stem}.tar.gz"
    checksum = output_dir / f"{stem}.tar.gz.sha256"
    manifest_file = output_dir / f"{stem}.manifest.json"

    def append(tar, name, file_object, size):
        header = tarfile.TarInfo(f"padiki-wheels/{name}")
        header.size = size
        header.mode = 0o644
        header.mtime = header.uid = header.gid = 0
        header.uname = header.gname = ""
        tar.addfile(header, file_object)

    with archive.open("wb") as out:
        with gzip.GzipFile(fileobj=out, mode="wb", filename="", mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tar:
                append(tar, "MANIFEST.json", io.BytesIO(manifest_bytes), len(manifest_bytes))
                with requirements.open("rb") as req:
                    append(tar, "requirements.txt", req, requirements.stat().st_size)
                for item in wheel_files:
                    with item.open("rb") as source:
                        append(tar, "wheels/" + item.name, source, item.stat().st_size)

    manifest_file.write_bytes(manifest_bytes)
    checksum.write_text(f"{sha(archive)}  {archive.name}\n", encoding="utf-8")
    print(f"Packaged {len(wheel_files)} offline wheels for {commit}")
    print(f"Archive: {archive}")
    return archive, checksum, manifest_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheels-dir", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, default=Path("requirements.txt"))
    parser.add_argument("--output-dir", type=Path, default=Path("dist"))
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("Wheelhouse must be built with Python 3.11")
    if not sys.platform.startswith("linux"):
        raise SystemExit("Wheelhouse must be built on Linux")
    package(args.wheels_dir, args.requirements, args.output_dir, args.commit)


if __name__ == "__main__":
    main()
