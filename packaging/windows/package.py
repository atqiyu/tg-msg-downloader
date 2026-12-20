"""生成 Windows 便携 zip（并可选调用 Inno Setup 生成安装程序）。"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist" / "pyinstaller" / "tgmsg-web"
OUT = ROOT / "release"


def get_version() -> str:
    sys.path.insert(0, str(ROOT))
    import tgmsg

    return tgmsg.__version__


def build_portable(version: str) -> Path:
    name = f"tgmsg-web-{version}-windows-x64-portable"
    stage_parent = ROOT / "build" / "portable"
    stage = stage_parent / name
    if stage.exists():
        shutil.rmtree(stage)
    shutil.copytree(DIST, stage)
    shutil.copy2(ROOT / "packaging" / "windows" / "README.txt", stage / "README.txt")
    OUT.mkdir(parents=True, exist_ok=True)
    archive = shutil.make_archive(str(OUT / name), "zip", root_dir=stage_parent, base_dir=name)
    return Path(archive)


def build_installer(version: str, iscc: Path) -> Path:
    installer = OUT / f"tg-msg-downloader-setup-{version}-windows-x64.exe"
    if installer.exists():
        installer.unlink()
    cmd = [
        str(iscc),
        f"/DAppVersion={version}",
        f"/DSourceDir={DIST}",
        f"/DOutputDir={OUT}",
        f"/DProjectRoot={ROOT}",
        str(ROOT / "packaging" / "windows" / "installer.iss"),
    ]
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        raise SystemExit(f"Inno Setup 编译失败（退出码 {result.returncode}）")
    if not installer.is_file():
        raise SystemExit(f"未生成安装程序: {installer}")
    return installer


def main() -> int:
    version = sys.argv[1] if len(sys.argv) > 1 else get_version()
    if not (DIST / "tgmsg-web.exe").is_file():
        print(f"未找到 {DIST / 'tgmsg-web.exe'}，请先运行 python packaging/build.py", file=sys.stderr)
        return 1
    archive = build_portable(version)
    print(f"Portable zip: {archive}")

    iscc_arg = sys.argv[2] if len(sys.argv) > 2 else None
    iscc = Path(iscc_arg) if iscc_arg else None
    if iscc is None:
        for candidate in (
            Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
            Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
        ):
            if candidate.is_file():
                iscc = candidate
                break
    if iscc and iscc.is_file():
        print(f"Inno Setup installer: {build_installer(version, iscc)}")
    else:
        print("未找到 ISCC.exe，跳过安装程序构建（便携 zip 已生成）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
