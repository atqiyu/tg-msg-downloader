#!/usr/bin/env python3
"""Copy built rootfs/payload tarballs into Android assets and write manifest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tarfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def installed_size(path: Path) -> int:
    total = 0
    with tarfile.open(path, "r:gz") as tar:
        for member in tar.getmembers():
            if member.isfile():
                total += member.size
    return total


def project_version(repo_root: Path) -> str:
    init = repo_root / "tgmsg" / "__init__.py"
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init.read_text(encoding="utf-8"))
    if not match:
        raise RuntimeError("Unable to determine tgmsg version")
    return match.group(1)


def component(path: Path) -> dict:
    return {
        "file": path.name,
        "sha256": sha256_file(path),
        "size": path.stat().st_size,
        "installed_size": installed_size(path),
    }


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    android_root = repo_root / "android"
    parser = argparse.ArgumentParser(description="Prepare Android asset payloads")
    parser.add_argument(
        "--rootfs",
        type=Path,
        default=android_root / "build" / "rootfs.tar.gz",
    )
    parser.add_argument(
        "--payload",
        type=Path,
        default=android_root / "build" / "payload.tar.gz",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=android_root / "app" / "src" / "main" / "assets",
    )
    parser.add_argument("--version", default=None)
    args = parser.parse_args(argv)

    for path, label in ((args.rootfs, "rootfs"), (args.payload, "payload")):
        if not path.is_file():
            raise SystemExit(f"Missing {label} tarball: {path}")

    args.output.mkdir(parents=True, exist_ok=True)
    rootfs_target = args.output / "rootfs.tgz"
    payload_target = args.output / "payload.tgz"
    if args.rootfs.resolve() != rootfs_target.resolve():
        shutil.copyfile(args.rootfs, rootfs_target)
    if args.payload.resolve() != payload_target.resolve():
        shutil.copyfile(args.payload, payload_target)

    manifest = {
        "schema": 1,
        "version": args.version or project_version(repo_root),
        "rootfs": component(rootfs_target),
        "payload": component(payload_target),
    }
    (args.output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        "Prepared assets: "
        f"rootfs {manifest['rootfs']['size'] / 1048576:.2f} MiB, "
        f"payload {manifest['payload']['size'] / 1048576:.2f} MiB, "
        f"version {manifest['version']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
