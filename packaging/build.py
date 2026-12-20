"""用 PyInstaller 构建独立可执行目录（Windows / Linux 通用）。

前置条件：frontend/dist 已通过 `npm run build` 生成，当前环境已安装 requirements-dev.txt。
产物：dist/pyinstaller/tgmsg-web/（tgmsg-web.exe 或 tgmsg-web + _internal/）
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIST = ROOT / "frontend" / "dist"
BUILD_DIR = ROOT / "build" / "pyinstaller"
DIST_DIR = ROOT / "dist" / "pyinstaller"
SPEC_DIR = ROOT / "build" / "pyinstaller-spec"


def main() -> int:
    if not (FRONTEND_DIST / "index.html").is_file():
        print(
            "未找到 frontend/dist/index.html，请先在 frontend 目录运行: npm ci && npm run build",
            file=sys.stderr,
        )
        return 1

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("缺少 PyInstaller，请先运行: pip install -r requirements-dev.txt", file=sys.stderr)
        return 1

    for path in (BUILD_DIR, DIST_DIR, SPEC_DIR):
        if path.exists():
            shutil.rmtree(path)

    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "tgmsg-web",
        "--console",
        "--paths",
        str(ROOT),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR),
        "--specpath",
        str(SPEC_DIR),
        "--add-data",
        f"{FRONTEND_DIST}{os.pathsep}tgmsg/web/static",
        "--collect-submodules",
        "telethon",
        "--collect-submodules",
        "python_socks",
        "--hidden-import",
        "cryptg",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.asyncio",
        "--hidden-import",
        "uvicorn.protocols.http.h11_impl",
        "--hidden-import",
        "uvicorn.lifespan.on",
    ]

    icon = ROOT / "packaging" / "assets" / "icon.ico"
    if sys.platform == "win32" and icon.is_file():
        args += ["--icon", str(icon)]

    args.append(str(ROOT / "packaging" / "entrypoint.py"))

    print("Running:", " ".join(args))
    result = subprocess.run(args, cwd=ROOT)
    if result.returncode != 0:
        return result.returncode

    app_dir = DIST_DIR / "tgmsg-web"
    executable = app_dir / ("tgmsg-web.exe" if sys.platform == "win32" else "tgmsg-web")
    if not executable.is_file():
        print(f"构建完成但未找到可执行文件: {executable}", file=sys.stderr)
        return 1
    print(f"Built: {executable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
