#!/usr/bin/env bash
# 生成 Linux 发行包：便携 tar.gz（内含一键 install.sh）与 .deb 安装包
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${1:-$(cd "${ROOT}" && python3 -c 'import tgmsg; print(tgmsg.__version__)')}"
DIST="${ROOT}/dist/pyinstaller/tgmsg-web"
OUT="${ROOT}/release"

ARCH_RAW="$(uname -m)"
case "${ARCH_RAW}" in
  x86_64|amd64|x64)
    DEB_ARCH="amd64"
    TAR_ARCH="x64"
    ;;
  aarch64|arm64)
    DEB_ARCH="arm64"
    TAR_ARCH="arm64"
    ;;
  *)
    echo "错误：不支持的 Linux 架构 ${ARCH_RAW}（仅支持 x86_64 与 aarch64/arm64）" >&2
    exit 1
    ;;
esac

if [ ! -x "${DIST}/tgmsg-web" ] || [ ! -d "${DIST}/_internal" ]; then
  echo "错误：未找到 PyInstaller 构建产物 ${DIST}/tgmsg-web，请先运行 python packaging/build.py" >&2
  exit 1
fi

mkdir -p "${OUT}"
rm -f "${OUT}/tgmsg-web-${VERSION}-linux-${TAR_ARCH}.tar.gz" "${OUT}/tgmsg-web_${VERSION}_${DEB_ARCH}.deb"

TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

# ------------------------------------------------------------------ 便携 tar.gz
PKG_NAME="tgmsg-web-${VERSION}-linux-${TAR_ARCH}"
PKG_DIR="${TMP}/tar/${PKG_NAME}"
mkdir -p "${PKG_DIR}"
cp -a "${DIST}/." "${PKG_DIR}/"
cp "${ROOT}/packaging/linux/install.sh" "${PKG_DIR}/install.sh"
cp "${ROOT}/packaging/linux/README.txt" "${PKG_DIR}/README.txt"
cp "${ROOT}/packaging/assets/icon-256.png" "${PKG_DIR}/tgmsg-web.png"
chmod +x "${PKG_DIR}/install.sh" "${PKG_DIR}/tgmsg-web"
tar -C "${TMP}/tar" -czf "${OUT}/${PKG_NAME}.tar.gz" "${PKG_NAME}"

# ------------------------------------------------------------------ .deb
DEB="${TMP}/deb"
mkdir -p \
  "${DEB}/DEBIAN" \
  "${DEB}/opt/tgmsg-web" \
  "${DEB}/usr/bin" \
  "${DEB}/usr/share/applications" \
  "${DEB}/usr/share/icons/hicolor/256x256/apps"
cp -a "${DIST}/." "${DEB}/opt/tgmsg-web/"
chmod 755 "${DEB}/opt/tgmsg-web/tgmsg-web"

cat > "${DEB}/usr/bin/tgmsg-web" <<'WRAPPER'
#!/bin/sh
exec /opt/tgmsg-web/tgmsg-web "$@"
WRAPPER
chmod 755 "${DEB}/usr/bin/tgmsg-web"

cp "${ROOT}/packaging/assets/icon-256.png" \
  "${DEB}/usr/share/icons/hicolor/256x256/apps/tgmsg-web.png"

cat > "${DEB}/usr/share/applications/tgmsg-web.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=TG Message Downloader
Name[zh_CN]=TG 消息下载器
Comment=Download Telegram messages, media and metadata in a local WebUI
Exec=tgmsg-web
Icon=tgmsg-web
Terminal=true
Categories=Network;FileTransfer;Utility;
StartupNotify=true
DESKTOP
chmod 644 "${DEB}/usr/share/applications/tgmsg-web.desktop"

INSTALLED_SIZE="$(du -sk "${DEB}/opt" | cut -f1)"
cat > "${DEB}/DEBIAN/control" <<EOF
Package: tgmsg-web
Version: ${VERSION}
Section: net
Priority: optional
Architecture: ${DEB_ARCH}
Installed-Size: ${INSTALLED_SIZE}
Maintainer: atqiyu <1317436857@qq.com>
Homepage: https://github.com/atqiyu/tg-msg-downloader
Description: Telegram message downloader with a local WebUI
 Download specific Telegram messages including text, metadata, media,
 albums and comments. Runs a local web server and opens the browser.
EOF
chmod 644 "${DEB}/DEBIAN/control"

dpkg-deb --build --root-owner-group "${DEB}" "${OUT}/tgmsg-web_${VERSION}_${DEB_ARCH}.deb"

echo "Linux packages written to ${OUT} (${ARCH_RAW}, deb arch ${DEB_ARCH}):"
ls -lh "${OUT}/${PKG_NAME}.tar.gz" "${OUT}/tgmsg-web_${VERSION}_${DEB_ARCH}.deb"
