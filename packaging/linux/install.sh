#!/usr/bin/env bash
# TG Message Downloader — 用户级一键安装脚本（无需 root / Python / pip）
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${HOME}/.local"
APP_DIR="${PREFIX}/share/tgmsg-web"
BIN_DIR="${PREFIX}/bin"
DESKTOP_DIR="${PREFIX}/share/applications"
ICON_DIR="${PREFIX}/share/icons/hicolor/256x256/apps"

if [ ! -x "${DIR}/tgmsg-web" ] || [ ! -d "${DIR}/_internal" ]; then
  echo "错误：当前目录缺少 tgmsg-web 或 _internal，请在解压后的发行包目录内运行本脚本。" >&2
  exit 1
fi

mkdir -p "${APP_DIR}" "${BIN_DIR}" "${DESKTOP_DIR}" "${ICON_DIR}"
rm -rf "${APP_DIR}/_internal" "${APP_DIR}/tgmsg-web"
cp -a "${DIR}/tgmsg-web" "${APP_DIR}/tgmsg-web"
cp -a "${DIR}/_internal" "${APP_DIR}/_internal"
chmod +x "${APP_DIR}/tgmsg-web"

cat > "${BIN_DIR}/tgmsg-web" <<EOF
#!/usr/bin/env bash
exec "${APP_DIR}/tgmsg-web" "\$@"
EOF
chmod +x "${BIN_DIR}/tgmsg-web"

cp "${DIR}/tgmsg-web.png" "${ICON_DIR}/tgmsg-web.png"
cat > "${DESKTOP_DIR}/tgmsg-web.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=TG Message Downloader
Name[zh_CN]=TG 消息下载器
Comment=Download Telegram messages, media and metadata in a local WebUI
Exec="${BIN_DIR}/tgmsg-web"
Icon=${ICON_DIR}/tgmsg-web.png
Terminal=true
Categories=Network;FileTransfer;Utility;
StartupNotify=true
EOF
chmod +x "${DESKTOP_DIR}/tgmsg-web.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${DESKTOP_DIR}" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q "${PREFIX}/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "✅ 安装完成！"
echo "   程序目录: ${APP_DIR}"
echo "   启动命令: tgmsg-web（或在应用菜单中搜索 “TG Message Downloader”）"
echo "   数据目录: \${XDG_DATA_HOME:-\$HOME/.local/share}/tg-msg-downloader"
case ":${PATH}:" in
  *":${BIN_DIR}:"*) ;;
  *)
    echo ""
    echo "提示：${BIN_DIR} 不在当前 PATH 中。"
    echo "      可将下面一行加入 ~/.bashrc 或 ~/.zshrc 后重新打开终端："
    echo "      export PATH=\"${BIN_DIR}:\$PATH\""
    ;;
esac
echo ""
echo "卸载：删除 ${BIN_DIR}/tgmsg-web、${APP_DIR}、${DESKTOP_DIR}/tgmsg-web.desktop 和 ${ICON_DIR}/tgmsg-web.png 即可。"
