#!/usr/bin/env python3
"""Build the relocatable aarch64 Linux backend payload bundled with the app.

The payload contains a stripped, relocatable CPython 3.12 runtime, pinned
aarch64 Linux wheels for all backend dependencies, the current ``tgmsg``
source package and the built React frontend. The archive is a tar.gz whose
entries are rooted at ``python/`` so it can be extracted to /opt/tgmsg.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

RUNTIME_NAME = "cpython-3.12.16-aarch64-install_only_stripped.tar.gz"
RUNTIME_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    "20261215/cpython-3.12.16%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz"
)
RUNTIME_SHA256 = "377068f63325422b75679c9c1b3f9a73d5630ea545b289cfe4bc6b969dfd1c20"
PYAES_VERSION = "1.6.1"

PYTHON_MINOR = "3.12"
RUNTIME_ROOT = "python"
SITE_PACKAGES = f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/site-packages"

# Runtime paths not needed by the headless backend.
RUNTIME_PRUNE_PREFIXES = (
    f"{RUNTIME_ROOT}/include/",
    f"{RUNTIME_ROOT}/share/",
    f"{RUNTIME_ROOT}/lib/tcl",
    f"{RUNTIME_ROOT}/lib/tk",
    f"{RUNTIME_ROOT}/lib/itcl",
    f"{RUNTIME_ROOT}/lib/tdbc",
    f"{RUNTIME_ROOT}/lib/libtcl",
    f"{RUNTIME_ROOT}/lib/libtk",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/ensurepip/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/idlelib/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/tkinter/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/turtledemo/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/lib2to3/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/pydoc_data/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/test/",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/config-",
    f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}/site-packages/",
)

RUNTIME_PRUNE_FILES = {
    f"{RUNTIME_ROOT}/bin/2to3",
    f"{RUNTIME_ROOT}/bin/2to3-3.12",
    f"{RUNTIME_ROOT}/bin/idle3",
    f"{RUNTIME_ROOT}/bin/idle3.12",
    f"{RUNTIME_ROOT}/bin/pip",
    f"{RUNTIME_ROOT}/bin/pip3",
    f"{RUNTIME_ROOT}/bin/pip3.12",
    f"{RUNTIME_ROOT}/bin/pydoc3",
    f"{RUNTIME_ROOT}/bin/pydoc3.12",
    f"{RUNTIME_ROOT}/bin/python3-config",
    f"{RUNTIME_ROOT}/bin/python3.12-config",
}

FIXED_MTIME = 0
FIXED_UID = 0
FIXED_GID = 0


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path, expected_sha256: str) -> None:
    if dest.is_file() and sha256_file(dest) == expected_sha256:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"Downloading {url} ...", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "tgmsg-android-builder"})
    with urllib.request.urlopen(req, timeout=180) as response, tmp.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 1024)
    actual = sha256_file(tmp)
    if actual != expected_sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"SHA256 mismatch for {dest.name}: expected {expected_sha256}, got {actual}"
        )
    tmp.replace(dest)


def run_pip(args: list[str], *, quiet: bool = True) -> None:
    cmd = [sys.executable, "-m", "pip", *args]
    print(" ".join(cmd), flush=True)
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise RuntimeError(f"pip command failed with exit code {proc.returncode}")


def ensure_wheels(
    requirements: Path, wheels_dir: Path, sdist_dir: Path
) -> tuple[list[Path], Path]:
    wheels_dir.mkdir(parents=True, exist_ok=True)
    sdist_dir.mkdir(parents=True, exist_ok=True)
    wheel_files = sorted(wheels_dir.glob("*.whl"))
    if not wheel_files:
        run_pip(
            [
                "download",
                "--dest",
                str(wheels_dir),
                "--platform",
                "manylinux_2_28_aarch64",
                "--platform",
                "manylinux2014_aarch64",
                "--platform",
                "manylinux_2_17_aarch64",
                "--python-version",
                PYTHON_MINOR,
                "--implementation",
                "cp",
                "--abi",
                f"cp{PYTHON_MINOR.replace('.', '')}",
                "--only-binary=:all:",
                "--no-deps",
                "-r",
                str(requirements),
            ]
        )
        wheel_files = sorted(wheels_dir.glob("*.whl"))
    pyaes_sdists = sorted(sdist_dir.glob(f"pyaes-{PYAES_VERSION}.tar.gz"))
    if not pyaes_sdists:
        run_pip(
            [
                "download",
                "--dest",
                str(sdist_dir),
                "--no-deps",
                "--no-binary=:all:",
                f"pyaes=={PYAES_VERSION}",
            ]
        )
        pyaes_sdists = sorted(sdist_dir.glob(f"pyaes-{PYAES_VERSION}.tar.gz"))
    if not wheel_files or not pyaes_sdists:
        raise RuntimeError("Failed to prepare payload wheels")
    return wheel_files, pyaes_sdists[0]


def clone_info(info: tarfile.TarInfo) -> tarfile.TarInfo:
    cloned = tarfile.TarInfo(info.name)
    cloned.type = info.type
    cloned.mode = info.mode
    cloned.size = info.size
    cloned.mtime = FIXED_MTIME
    cloned.uid = FIXED_UID
    cloned.gid = FIXED_GID
    cloned.uname = "root"
    cloned.gname = "root"
    cloned.linkname = info.linkname
    return cloned


def is_pruned_runtime(name: str) -> bool:
    if name in RUNTIME_PRUNE_FILES:
        return True
    return any(name.startswith(prefix) for prefix in RUNTIME_PRUNE_PREFIXES)


def add_bytes(
    entries: dict[str, tuple[tarfile.TarInfo, bytes | None, Path | None]],
    path: str,
    data: bytes,
    mode: int = 0o644,
) -> None:
    info = tarfile.TarInfo(path)
    info.size = len(data)
    info.mode = mode
    info.mtime = FIXED_MTIME
    entries[path] = (info, data, None)


def add_dir(
    entries: dict[str, tuple[tarfile.TarInfo, bytes | None, Path | None]],
    path: str,
    mode: int = 0o755,
) -> None:
    if path in entries:
        info = entries[path][0]
        if not info.isdir():
            info.type = tarfile.DIRTYPE
            info.size = 0
            info.linkname = ""
        info.mode = mode
        return
    info = tarfile.TarInfo(path)
    info.type = tarfile.DIRTYPE
    info.mode = mode
    info.mtime = FIXED_MTIME
    entries[path] = (info, None, None)


def build_payload(
    repo_root: Path,
    cache_dir: Path,
    requirements: Path,
    output: Path,
) -> None:
    frontend_dist = repo_root / "frontend" / "dist"
    if not (frontend_dist / "index.html").is_file():
        raise RuntimeError("frontend/dist/index.html not found; run `npm run build` first")
    tgmsg_src = repo_root / "tgmsg"
    if not (tgmsg_src / "__init__.py").is_file():
        raise RuntimeError(f"tgmsg package not found at {tgmsg_src}")

    runtime_path = cache_dir / RUNTIME_NAME
    download(RUNTIME_URL, runtime_path, RUNTIME_SHA256)
    wheels, pyaes_sdist = ensure_wheels(
        requirements, cache_dir / "payload-wheels", cache_dir / "payload-sdist"
    )

    temp_dir = Path(tempfile.mkdtemp(prefix="tgmsg-payload-"))
    try:
        entries: dict[str, tuple[tarfile.TarInfo, bytes | None, Path | None]] = {}

        runtime_tar = tarfile.open(runtime_path, "r:gz")
        payload_dir = temp_dir / "runtime"
        payload_dir.mkdir()
        counter = 0
        for member in runtime_tar.getmembers():
            name = member.name.rstrip("/")
            if not name or name == ".":
                continue
            if is_pruned_runtime(name):
                continue
            info = clone_info(member)
            info.name = name
            if member.isfile():
                extracted = payload_dir / f"{counter:06d}"
                counter += 1
                with runtime_tar.extractfile(member) as src, extracted.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                entries[name] = (info, None, extracted)
            elif member.issym() or member.islnk():
                info.size = 0
                entries[name] = (info, None, None)
            else:
                info.size = 0
                entries[name] = (info, None, None)

        # Ensure site-packages exists after pruning the runtime's pip install.
        add_dir(entries, SITE_PACKAGES)
        for parent in (
            f"{RUNTIME_ROOT}",
            f"{RUNTIME_ROOT}/lib",
            f"{RUNTIME_ROOT}/lib/python{PYTHON_MINOR}",
        ):
            add_dir(entries, parent)

        # Unpack wheels into site-packages.
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    rel = info.filename
                    if rel.startswith("/") or ".." in Path(rel).parts:
                        raise RuntimeError(f"Unsafe wheel entry {rel!r} in {wheel.name}")
                    target = f"{SITE_PACKAGES}/{rel}"
                    data = zf.read(info)
                    mode = 0o755 if rel.endswith(".so") or rel.endswith(".pyd") else 0o644
                    add_bytes(entries, target, data, mode)

        # pyaes publishes only an sdist; copy its package directory.
        with tarfile.open(pyaes_sdist, "r:gz") as st:
            prefix = f"pyaes-{PYAES_VERSION}/pyaes/"
            for member in st.getmembers():
                if not member.isfile() or not member.name.startswith(prefix):
                    continue
                rel = member.name[len(prefix) :]
                if not rel or rel.startswith("test"):
                    continue
                data = st.extractfile(member).read()
                add_bytes(entries, f"{SITE_PACKAGES}/pyaes/{rel}", data, 0o644)

        # Copy the current tgmsg source package (without caches/old static files).
        for path in sorted(tgmsg_src.rglob("*")):
            rel = path.relative_to(tgmsg_src)
            if "__pycache__" in rel.parts or path.suffix in (".pyc", ".pyo"):
                continue
            if rel.parts[:2] == ("web", "static"):
                continue
            if path.is_dir():
                add_dir(entries, f"{SITE_PACKAGES}/tgmsg/{rel.as_posix()}")
            elif path.is_file():
                target = f"{SITE_PACKAGES}/tgmsg/{rel.as_posix()}"
                data = path.read_bytes()
                add_bytes(entries, target, data, 0o644)
        add_dir(entries, f"{SITE_PACKAGES}/tgmsg")
        add_dir(entries, f"{SITE_PACKAGES}/tgmsg/web")

        # Copy the built frontend to tgmsg/web/static where find_static_dir() looks.
        static_root = f"{SITE_PACKAGES}/tgmsg/web/static"
        add_dir(entries, static_root)
        for path in sorted(frontend_dist.rglob("*")):
            rel = path.relative_to(frontend_dist)
            if path.is_dir():
                add_dir(entries, f"{static_root}/{rel.as_posix()}")
            elif path.is_file():
                data = path.read_bytes()
                add_bytes(entries, f"{static_root}/{rel.as_posix()}", data, 0o644)

        # Ensure python binaries are executable.
        for name in (
            f"{RUNTIME_ROOT}/bin/python",
            f"{RUNTIME_ROOT}/bin/python3",
            f"{RUNTIME_ROOT}/bin/python3.12",
        ):
            if name in entries and entries[name][0].isfile():
                entries[name][0].mode = 0o755

        output.parent.mkdir(parents=True, exist_ok=True)
        tmp_output = output.with_suffix(output.suffix + ".part")
        with tmp_output.open("wb") as raw_out:
            with gzip.GzipFile(fileobj=raw_out, mode="wb", compresslevel=9, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as out_tar:
                    for name in sorted(entries):
                        info, data, file_path = entries[name]
                        info.name = name
                        if data is not None:
                            info.size = len(data)
                            out_tar.addfile(info, io.BytesIO(data))
                        elif file_path is not None:
                            info.size = file_path.stat().st_size
                            with file_path.open("rb") as handle:
                                out_tar.addfile(info, handle)
                        else:
                            info.size = 0
                            out_tar.addfile(info)
        tmp_output.replace(output)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    size_mb = output.stat().st_size / (1024 * 1024)
    print(
        f"Built {output} ({size_mb:.2f} MiB, sha256={sha256_file(output)})",
        flush=True,
    )


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description="Build Android backend payload tar.gz")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=repo_root / "android" / "build" / "cache",
    )
    parser.add_argument(
        "--requirements",
        type=Path,
        default=repo_root / "android" / "payload-requirements.txt",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "android" / "build" / "payload.tar.gz",
    )
    args = parser.parse_args(argv)
    build_payload(repo_root, args.cache_dir, args.requirements, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
