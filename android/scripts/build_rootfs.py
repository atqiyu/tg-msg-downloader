#!/usr/bin/env python3
"""Build the minimal Ubuntu 22.04 arm64 rootfs bundled with the Android app.

The rootfs is derived from the official Ubuntu Base 22.04.5 arm64 tarball plus
ca-certificates and tzdata files extracted from the matching Ubuntu packages.
No chroot or root privileges are required: the archive is transformed in
memory/streaming, so the script works on Windows and Linux alike.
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
from pathlib import Path

BASE_NAME = "ubuntu-base-22.04.5-base-arm64.tar.gz"
BASE_URL = (
    "https://cdimage.ubuntu.com/ubuntu-base/releases/22.04/release/" + BASE_NAME
)
BASE_SHA256 = "075d4abd2817a5023ab0a82f5cb314c5ec0aa64a9c0b40fd3154ca3bfdae979f"

DEBS = [
    (
        "ca-certificates_20211016_all.deb",
        "http://ports.ubuntu.com/ubuntu-ports/pool/main/c/ca-certificates/"
        "ca-certificates_20211016_all.deb",
        "1eb968fb717640d4661f777a3e1ffb4c4fef956bcd24e1084ff1a7e5ee2f4a03",
    ),
    (
        "tzdata_2022a-0ubuntu1_all.deb",
        "http://ports.ubuntu.com/ubuntu-ports/pool/main/t/tzdata/"
        "tzdata_2022a-0ubuntu1_all.deb",
        "1fca96a6f5173fa7e448c85b1daae713a7a5e8d2401d189616a20d0d7a807c1d",
    ),
]

# Paths pruned from Ubuntu Base to keep the APK small. None are needed at
# runtime (the app ships a frozen/relocatable Python and the WebUI).
PRUNE_PREFIXES = (
    "usr/share/doc/",
    "usr/share/man/",
    "usr/share/info/",
    "usr/share/locale/",
    "usr/share/perl/",
    "usr/share/perl5/",
    "var/cache/",
    "var/log/",
    "var/lib/apt/lists/",
)

PRUNE_FILES = {
    "usr/bin/perl",
    "usr/bin/perl5.34.0",
    "usr/bin/perl5.34.0-real",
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
    with urllib.request.urlopen(req, timeout=120) as response, tmp.open("wb") as out:
        shutil.copyfileobj(response, out, length=1024 * 1024)
    actual = sha256_file(tmp)
    if actual != expected_sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"SHA256 mismatch for {dest.name}: expected {expected_sha256}, got {actual}"
        )
    tmp.replace(dest)


def _decompress_zstd(data: bytes) -> bytes:
    try:
        from compression import zstd  # Python 3.14+

        return zstd.decompress(data)
    except ImportError:
        pass
    tool = shutil.which("zstd")
    if not tool:
        raise RuntimeError(
            "Reading .deb files requires Python 3.14+ (compression.zstd) or the zstd CLI"
        )
    proc = subprocess.run(
        [tool, "-dc"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
    return proc.stdout


def read_deb_data_tar(deb_path: Path) -> tarfile.TarFile:
    data = deb_path.read_bytes()
    if data[:8] != b"!<arch>\n":
        raise ValueError(f"Not a Debian ar archive: {deb_path}")
    offset = 8
    while offset + 60 <= len(data):
        header = data[offset : offset + 60]
        offset += 60
        name = header[:16].decode("ascii", "replace").strip().rstrip("/")
        try:
            size = int(header[48:58].decode("ascii").strip())
        except ValueError as exc:
            raise ValueError(f"Malformed ar header in {deb_path}") from exc
        body = data[offset : offset + size]
        offset += size + (size & 1)
        if not name.startswith("data.tar"):
            continue
        if name.endswith(".zst"):
            raw = _decompress_zstd(body)
        elif name.endswith(".gz"):
            raw = gzip.decompress(body)
        elif name.endswith(".xz"):
            import lzma

            raw = lzma.decompress(body)
        else:
            raw = body
        return tarfile.open(fileobj=io.BytesIO(raw), mode="r:")
    raise ValueError(f"No data.tar member in {deb_path}")


def normalize(name: str) -> str:
    name = name.lstrip("./")
    return name.rstrip("/")


def should_prune(name: str) -> bool:
    clean = normalize(name)
    if not clean:
        return False
    if clean in PRUNE_FILES:
        return True
    return any(clean.startswith(prefix) or (clean + "/") == prefix for prefix in PRUNE_PREFIXES)


def clone_info(info: tarfile.TarInfo, *, mtime: int = FIXED_MTIME) -> tarfile.TarInfo:
    cloned = tarfile.TarInfo(info.name)
    cloned.type = info.type
    cloned.mode = info.mode
    cloned.size = info.size
    cloned.mtime = mtime
    cloned.uid = FIXED_UID
    cloned.gid = FIXED_GID
    cloned.uname = "root"
    cloned.gname = "root"
    cloned.linkname = info.linkname
    cloned.devmajor = info.devmajor
    cloned.devminor = info.devminor
    return cloned


def build_rootfs(
    cache_dir: Path, output: Path, *, keep_existing: bool = False
) -> None:
    base_path = cache_dir / BASE_NAME
    download(BASE_URL, base_path, BASE_SHA256)
    deb_paths = {}
    for name, url, sha in DEBS:
        path = cache_dir / name
        download(url, path, sha)
        deb_paths[name] = path

    ca_deb = read_deb_data_tar(deb_paths["ca-certificates_20211016_all.deb"])
    tz_deb = read_deb_data_tar(deb_paths["tzdata_2022a-0ubuntu1_all.deb"])

    entries: dict[str, tuple[tarfile.TarInfo, bytes | None, Path | None]] = {}

    # Read base tarball into a temporary staging directory? Keep member data in
    # memory only for small files; stream regular files by copying via extractfile
    # when writing. To make ordering/filtering simple, we store TarInfo and a
    # source path by extracting only regular file payloads to a temp dir.
    temp_dir = Path(tempfile.mkdtemp(prefix="tgmsg-rootfs-"))
    try:
        base_tar = tarfile.open(base_path, "r:gz")
        payload_dir = temp_dir / "payload"
        payload_dir.mkdir()
        counter = 0
        for member in base_tar.getmembers():
            name = normalize(member.name)
            if not name or should_prune(name):
                continue
            info = clone_info(member)
            info.name = name
            payload_path = None
            data = None
            if member.isfile():
                extracted = payload_dir / f"{counter:06d}"
                counter += 1
                with base_tar.extractfile(member) as src, extracted.open("wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                payload_path = extracted
                info.size = member.size
            elif member.islnk() or member.issym():
                target = normalize(member.linkname) if member.islnk() else member.linkname
                if member.islnk():
                    target = normalize(member.linkname)
                    if should_prune(target):
                        continue
                info.linkname = target
                info.size = 0
            elif member.isdir():
                info.size = 0
            elif member.isreg():
                info.size = 0
            entries[name] = (info, data, payload_path)

        # Add ca-certificates package files, and generate the OpenSSL bundle.
        combined_certs: list[bytes] = []
        for member in ca_deb.getmembers():
            name = normalize(member.name)
            if not name:
                continue
            if member.isdir():
                if name not in entries:
                    entries[name] = (clone_info(member), None, None)
                entries[name][0].name = name
                continue
            if member.isfile():
                if name.startswith("usr/share/ca-certificates/mozilla/") and name.endswith(
                    ".crt"
                ):
                    combined_certs.append(ca_deb.extractfile(member).read())
                data = ca_deb.extractfile(member).read()
                info = clone_info(member)
                info.name = name
                entries[name] = (info, data, None)
            elif member.issym() or member.islnk():
                info = clone_info(member)
                info.name = name
                entries[name] = (info, None, None)

        cert_bundle = b"".join(
            cert if cert.endswith(b"\n") else cert + b"\n" for cert in combined_certs
        )
        cert_info = tarfile.TarInfo("etc/ssl/certs/ca-certificates.crt")
        cert_info.mode = 0o644
        cert_info.mtime = FIXED_MTIME
        cert_info.size = len(cert_bundle)
        entries["etc/ssl/certs/ca-certificates.crt"] = (cert_info, cert_bundle, None)
        entries.setdefault(
            "etc/ssl/certs",
            (clone_info(tarfile.TarInfo("etc/ssl/certs")), None, None),
        )
        entries["etc/ssl/certs"][0].type = tarfile.DIRTYPE
        entries["etc/ssl/certs"][0].mode = 0o755
        entries["etc/ssl/certs"][0].name = "etc/ssl/certs"

        # Add tzdata zoneinfo files (skip right/ and posix/ variants and docs).
        for member in tz_deb.getmembers():
            name = normalize(member.name)
            if not name or not name.startswith("usr/share/zoneinfo/"):
                continue
            if name.startswith(("usr/share/zoneinfo/right/", "usr/share/zoneinfo/posix/")):
                continue
            if member.isdir():
                entries.setdefault(name, (clone_info(member), None, None))
                entries[name][0].name = name
            elif member.isfile():
                data = tz_deb.extractfile(member).read()
                info = clone_info(member)
                info.name = name
                entries[name] = (info, data, None)
            elif member.issym() or member.islnk():
                info = clone_info(member)
                info.name = name
                entries[name] = (info, None, None)

        # Runtime configuration expected inside the guest.
        def put_file(path: str, content: bytes, mode: int = 0o644) -> None:
            info = tarfile.TarInfo(path)
            info.size = len(content)
            info.mode = mode
            info.mtime = FIXED_MTIME
            entries[path] = (info, content, None)

        def ensure_dir(path: str, mode: int = 0o755) -> None:
            if path not in entries:
                info = tarfile.TarInfo(path)
                info.type = tarfile.DIRTYPE
                info.mode = mode
                info.mtime = FIXED_MTIME
                entries[path] = (info, None, None)
            else:
                entries[path][0].type = tarfile.DIRTYPE
                entries[path][0].size = 0
                entries[path][0].mode = mode

        put_file("etc/hosts", b"127.0.0.1 localhost\n::1 localhost\n")
        put_file("etc/resolv.conf", b"")
        put_file("etc/hostname", b"tgmsg\n")
        put_file("etc/timezone", b"Asia/Shanghai\n")
        ensure_dir("tmp", 0o1777)
        ensure_dir("mnt", 0o755)
        ensure_dir("mnt/tgmsg-data", 0o755)
        ensure_dir("root", 0o700)

        # Default /etc/localtime as a symlink to Asia/Shanghai; the app also
        # passes TZ from the Android system timezone at startup.
        localtime = tarfile.TarInfo("etc/localtime")
        localtime.type = tarfile.SYMTYPE
        localtime.linkname = "/usr/share/zoneinfo/Asia/Shanghai"
        localtime.mode = 0o777
        entries["etc/localtime"] = (localtime, None, None)

        output.parent.mkdir(parents=True, exist_ok=True)
        tmp_output = output.with_suffix(output.suffix + ".part")
        with tmp_output.open("wb") as raw_out:
            with gzip.GzipFile(fileobj=raw_out, mode="wb", compresslevel=9, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as out_tar:
                    for name in sorted(entries):
                        info, data, payload_path = entries[name]
                        info.name = name
                        if data is not None:
                            info.size = len(data)
                            out_tar.addfile(info, io.BytesIO(data))
                        elif payload_path is not None:
                            info.size = payload_path.stat().st_size
                            with payload_path.open("rb") as handle:
                                out_tar.addfile(info, handle)
                        else:
                            info.size = 0 if not info.islnk() else info.size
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
    parser = argparse.ArgumentParser(description="Build Ubuntu 22.04 arm64 rootfs tar.gz")
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=repo_root / "android" / "build" / "cache",
        help="directory for downloaded base tarball and .deb packages",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=repo_root / "android" / "build" / "rootfs.tar.gz",
        help="output rootfs tarball path",
    )
    args = parser.parse_args(argv)
    build_rootfs(args.cache_dir, args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
