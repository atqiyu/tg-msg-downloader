TG Message Downloader (Linux x64 / ARM64)
=========================================

本目录是独立可执行版本，已内置 Python 运行时、Telethon、cryptg 与前端页面，
无需安装 Python，也无需手动创建虚拟环境或安装依赖。
请确认下载的版本与系统架构一致：x64 适用于 x86_64（amd64）系统，
arm64 适用于 aarch64/arm64 系统。需要 glibc 2.35 及以上
（Ubuntu 22.04+ / Debian 12+ 等）。

安装方式一：一键安装脚本（无需 root，推荐）
------------------------------------------
在当前目录打开终端，运行：

  ./install.sh

脚本会把程序安装到 ~/.local/share/tgmsg-web，并在 ~/.local/bin/tgmsg-web
创建启动命令，同时添加应用菜单项（TG Message Downloader）。
之后在应用菜单点击图标，或在终端运行 `tgmsg-web` 即可（若提示找不到命令，
请重新打开终端，或把 ~/.local/bin 加入 PATH）。

安装方式二：直接运行（不安装）
------------------------------
  ./tgmsg-web

安装方式三：.deb 包（Debian / Ubuntu 等）
-----------------------------------------
下载与系统架构匹配的 deb 包（x86_64 选 amd64，aarch64/arm64 选 arm64），
即 tgmsg-web_<版本>_amd64.deb 或 tgmsg-web_<版本>_arm64.deb，然后双击安装，或执行：

  sudo apt install ./tgmsg-web_<版本>_<架构>.deb

使用 `uname -m` 可以查看当前架构。

启动与停止
----------
启动后会自动打开默认浏览器（默认地址 http://127.0.0.1:8765）。
程序运行在终端中，按 Ctrl+C 或关闭终端即可停止服务。
首次使用需在页面中填写 Telegram API ID / API Hash，然后按提示完成手机号验证码登录。

数据位置
--------
配置、session、下载文件保存在：
  ${XDG_DATA_HOME:-~/.local/share}/tg-msg-downloader

更新版本
--------
直接更新程序文件即可保留登录状态，无需重新登录和验证：
  - tar.gz 一键安装：运行新版目录中的 ./install.sh（只替换 ~/.local/share/tgmsg-web）
  - .deb 安装包：sudo apt install ./tgmsg-web_<新版本>_<架构>.deb
  - 直接运行便携版：解压新版并替换程序目录
配置和 session 位于上述用户数据目录，不会被覆盖。
更新前请关闭程序窗口，不要点击页面中的“退出登录”（会注销会话并删除 session 文件）。
如果之前自定义了 --data-dir 或 TGMSG_DATA_DIR，更新后请继续使用相同的目录。

命令行参数
----------
  tgmsg-web --port 8765          指定端口（默认 8765，被占用时自动顺延）
  tgmsg-web --no-browser         不自动打开浏览器
  tgmsg-web --data-dir ~/tgdata  指定数据目录
  tgmsg-web --help               查看全部参数

安全提示
--------
服务默认只监听本机 127.0.0.1，不会暴露到局域网。请勿将 --host 改为 0.0.0.0
后在不可信网络中使用。config.yaml 与 *.session 包含敏感凭证，请勿分享。

项目主页：https://github.com/atqiyu/tg-msg-downloader
