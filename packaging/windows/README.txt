TG Message Downloader (Windows 便携版)
=====================================

本目录是独立可执行版本，已内置 Python 运行时、Telethon、cryptg 与前端页面，
无需安装 Python，也无需手动创建虚拟环境或安装依赖。
请确认下载的版本与系统架构一致（x64 适用于普通 Intel/AMD 电脑，arm64 适用于
Windows 11 ARM64 设备，如骁龙本）。

使用方法
--------
1. 双击 tgmsg-web.exe。
2. 程序会启动本地服务并自动打开默认浏览器（地址通常为 http://127.0.0.1:8765）。
3. 首次使用在页面中填写 Telegram API ID / API Hash，然后按提示输入手机号和验证码登录。
4. 保持黑色控制台窗口开启；关闭窗口或按 Ctrl+C 即可停止服务。

数据位置
--------
配置、登录 session、下载文件和下载记录保存在：
  %APPDATA%\tg-msg-downloader
（在资源管理器地址栏输入 %APPDATA% 回车即可看到该目录）

如需改用其他目录，可设置环境变量 TGMSG_DATA_DIR 后启动，例如：
  set TGMSG_DATA_DIR=D:\tgmsg-data
  tgmsg-web.exe

更新版本
--------
直接运行新版安装程序覆盖安装，或解压新版便携包覆盖程序目录即可。
登录 session、配置和下载记录保存在 %APPDATA%\tg-msg-downloader，不会因更新被删除，
一般无需重新登录或输入验证码。

更新前请关闭程序窗口，不要点击页面中的“退出登录”（会注销会话并删除 session 文件）。
如果之前自定义了 --data-dir 或 TGMSG_DATA_DIR，更新后请继续使用相同的目录。
换电脑迁移时，先关闭程序，再复制数据目录中的 config.yaml 与 *.session 文件。
这些文件包含登录凭证，请勿分享。

命令行参数
----------
  tgmsg-web.exe --port 8765          指定端口（默认 8765，被占用时自动顺延）
  tgmsg-web.exe --no-browser         不自动打开浏览器
  tgmsg-web.exe --data-dir D:\data   指定数据目录
  tgmsg-web.exe --help               查看全部参数

安全提示
--------
服务默认只监听本机 127.0.0.1，不会暴露到局域网。请勿将 --host 改为 0.0.0.0
后在不可信网络中使用。config.yaml 与 *.session 包含敏感凭证，请勿分享。

项目主页：https://github.com/atqiyu/tg-msg-downloader
