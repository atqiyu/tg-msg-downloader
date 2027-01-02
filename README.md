# tg-msg-downloader

下载 Telegram 上**指定某条消息**的工具：支持消息链接、单条消息的文本与元数据、媒体文件下载、媒体组（相册）、评论导出，以及视频多画质选择。

提供两种使用方式：

- **WebUI 版（推荐）**：现代前端界面 + 本地 Python 后端，浏览器里完成登录、搜索聊天、连续消息流浏览、消息链接/ID/日期定位、提交下载和实时查看进度。
- **命令行版（CLI）**：保留 `tgmsg` 命令，适合脚本和终端用户。

基于 [Telethon](https://docs.telethon.dev/)，聚焦单条消息下载场景，比整群导出工具更轻量。

## 功能

- **WebUI**：支持深色/浅色主题切换（偏好持久化，Android 端同步原生系统栏与页面背景）与移动端 App 风格底部导航布局；仪表盘/下载页（支持直接打开消息链接位置）、聊天列表（分页、关键词搜索、类型过滤、归档开关、真实聊天头像、消息链接快速打开）、聊天消息流（按时间正序连续浏览，上下滚动自动加载更早/更新消息，输入消息链接、消息 ID 或日期快速跳转定位；相册按 `grouped_id` 合并成组且加载/分页不拆组；图片/视频等媒体缩略图；移动端固定顶部群组信息栏与返回按钮）、下载记录（完整保留全部记录，支持 JSON 导出/导入备份；支持消息正文与媒体全屏预览）、设置页
- **实时进度**：后台任务通过 SSE 推送下载进度、速度、剩余时间与执行日志，支持取消任务
- **下载方式**：
  - 公开频道/群组链接：`https://t.me/<username>/<消息ID>`
  - 私有频道/超级群链接：`https://t.me/c/<频道ID>/<消息ID>`
  - 论坛主题链接：`https://t.me/c/<频道ID>/<主题ID>/<消息ID>`（自动取最后一段作为消息 ID）
  - `tg://resolve?...`、`tg://privatepost?...`
  - 用户名/ID + 消息 ID：`@channel 123`、`-1001234567890 123`
  - 简写：`channel:123`、`-1001234567890:123`
- **CLI**：`tgmsg <target>`、`tgmsg list`、`tgmsg chats`、`tgmsg web`
- **Android App**：内置 proot Ubuntu 22.04 + Python 后端 + WebView WebUI，应用名为 **TG Message Downloader**，支持前台下载通知、分享链接、相册/下载自动导出、已导出媒体回环代理预览、容器存储 SAF 提供者、配置文件查看/导出、下载记录导入导出、主题切换与原生工具菜单（见 [`android/README.md`](android/README.md)）
- 下载消息正文、发送者、时间、统计信息、转发/回复信息、媒体信息
- 下载图片、视频、音频、语音、贴纸、GIF、文档、联系人 vCard 等媒体
- 视频画质选择：`1080p/720p/480p/worst/best/original`（利用 Telegram 的 `alt_documents` 多画质版本，优先 H.264；非原始版本文件名追加画质后缀，如 `视频_720p.mp4`）
- 高性能下载：`cryptg` C 扩展 AES 解密 + 多连接并行下载（默认 8 条连接，可调 0-20）
- 目标消息属于媒体组（相册）时**默认自动下载整组全部消息与媒体**（CLI 可用 `--no-album` 仅下载目标消息，WebUI 可在下载选项或下载页关闭「自动下载相册」）
- `--comments` 导出频道评论、`--no-media` 仅保存文本与元数据
- 以 JSON + 可读 TXT 双格式保存
- 首次交互式登录后复用 session 文件；旧连接断开/重连失败时会显式释放 SQLite session，遇到 `database is locked` 自动清理旧连接并重试一次；WebUI 启动时对数据目录加单实例锁，避免多个实例共用同一 session

## 一键安装（发布版本）

无需安装 Python、创建虚拟环境或手动安装依赖，发布包已内置运行时、Telethon、cryptg 和前端页面。

前往 [GitHub Releases](https://github.com/atqiyu/tg-msg-downloader/releases) 下载对应系统的文件：

### Windows（x64 / ARM64）

| 架构 | 文件 | 说明 |
|------|------|------|
| x64 | `tg-msg-downloader-setup-<版本>-windows-x64.exe` | 一键安装程序：双击安装，自动创建开始菜单与桌面快捷方式，安装完成后可立即启动 |
| x64 | `tgmsg-web-<版本>-windows-x64-portable.zip` | 便携版：解压后双击 `tgmsg-web.exe` 即可 |
| ARM64 | `tg-msg-downloader-setup-<版本>-windows-arm64.exe` | Windows 11 ARM64 一键安装程序（骁龙本、Parallels ARM 虚拟机等） |
| ARM64 | `tgmsg-web-<版本>-windows-arm64-portable.zip` | Windows 11 ARM64 便携版：解压后双击 `tgmsg-web.exe` 即可 |

- 启动后会打开一个控制台窗口并自动打开默认浏览器（默认 `http://127.0.0.1:8765`）；关闭控制台窗口或按 `Ctrl+C` 即停止服务。
- 配置、登录 session、下载文件和记录保存在 `%APPDATA%\tg-msg-downloader`。
- 安装版在 Windows「应用和功能」中可正常卸载；安装程序会检查系统架构，x64 与 ARM64 安装包请勿混用。
- 请根据系统类型选择版本：普通 Intel/AMD 电脑选 `x64`，Windows 11 ARM64 设备选 `arm64`。

### Linux（x64 / ARM64）

| 架构 | 文件 | 说明 |
|------|------|------|
| x64 | `tgmsg-web_<版本>_amd64.deb` | Debian/Ubuntu 等一键安装包：双击安装，或执行 `sudo apt install ./tgmsg-web_<版本>_amd64.deb` |
| x64 | `tgmsg-web-<版本>-linux-x64.tar.gz` | 通用便携包：解压后运行 `./install.sh` 一键安装到用户目录（无需 root），或直接执行 `./tgmsg-web` |
| ARM64 | `tgmsg-web_<版本>_arm64.deb` | Debian/Ubuntu ARM64 一键安装包（树莓派 4/5 64 位、ARM 服务器、Apple Silicon 虚拟机等） |
| ARM64 | `tgmsg-web-<版本>-linux-arm64.tar.gz` | ARM64 通用便携包：解压后运行 `./install.sh` 或直接执行 `./tgmsg-web` |

- `.deb` 安装后提供 `tgmsg-web` 命令和应用菜单项 **TG Message Downloader**。
- 便携包 `install.sh` 会安装到 `~/.local/share/tgmsg-web`，创建 `~/.local/bin/tgmsg-web` 和应用菜单项，并保留原目录；数据保存在 `${XDG_DATA_HOME:-~/.local/share}/tg-msg-downloader`。
- 启动后按 `Ctrl+C` 或关闭终端窗口即可停止服务。
- 需要 glibc 2.35 及以上（Ubuntu 22.04+、Debian 12+ 等）；用 `uname -m` 确认架构：`x86_64` 选 x64，`aarch64` 选 arm64。

> 发布包由 GitHub Actions 在 `windows-latest`、`windows-11-arm`、`ubuntu-22.04`、`ubuntu-22.04-arm` 四个原生架构运行器上自动构建并做冻结构建冒烟测试，详见 `.github/workflows/release.yml`。

## Android App（arm64）

Android 版是独立 APK（最低 Android 8.0，arm64-v8a）：应用内置精简 Ubuntu 22.04 运行环境（proot），启动内置的 Python 后端，并在 WebView 中加载同一套 React WebUI，无需 root、Termux 或电脑。

| 文件 | 说明 |
|------|------|
| `tg-msg-downloader-<版本>-android-arm64.apk` | 通用 arm64 APK，下载后直接安装（需允许安装未知来源应用） |

- 首次启动自动校验并解压内置运行环境（约 15 秒，之后冷启动约 2–3 秒）；所有数据存放在应用私有目录，不申请“所有文件访问”权限。
- 本地服务仅监听 `127.0.0.1` 随机端口并由每次启动的随机 Token 保护；WebView 与原生轮询都通过 Token/Cookie 鉴权。
- 原生增强：前台服务与下载进度通知（支持取消）、熄屏下载 WakeLock、系统分享接收 `t.me`/`tg://` 消息链接并自动预填、任务完成后自动导出到系统媒体库/下载目录（按 `tgmsgdown/<聊天名>/<消息ID>/` 分目录：图片 `Pictures/`、视频 `Movies/`、其他文件与元数据 `Download/`；媒体导出成功后自动删除应用私有副本避免双份占用，结果卡片显示“已导出”路径；已导出媒体可通过原生本机回环代理在 WebUI 内预览/全屏播放；下载记录支持选择删除，并可同时删除任务输出目录与已导出文件）、相册下载复用并行 MTProto 连接池并直连文件所在 DC、日志导出、配置文件查看/导出、完整下载记录导出/导入（通过系统文件选择器选择 JSON）、登录会话加密导出/导入（AES-256-GCM + PBKDF2，通过系统文件选择器保存/读取）、系统文件管理器/MT 管理器可通过 SAF 文档提供者「TGMsg 容器存储」访问容器内 `/mnt/tgmsg-data`（config.yaml、session、output、下载记录，数据仍保存在应用私有目录）、深色/浅色主题同步、聊天页固定群组信息栏与 Android 返回手势修复、重启服务、重置运行环境（保留配置与登录会话）与电池优化设置。
- 顶部导航栏（登录页右上角）提供「Android 工具」入口，底部卡片式面板按服务/登录会话/配置与存储/系统分组（查看配置、导出配置、容器存储、下载会话等）；覆盖安装更新只要签名一致就会保留登录 session，无需重新登录。
- 详细架构、安全设计、签名与本地构建步骤见 [`android/README.md`](android/README.md)。

## 从源码运行

要求 Python 3.10+（CI 在 x64/ARM64 的 Windows 与 Linux 上使用 Python 3.12 测试，本机另用 Python 3.14 验证），前端构建需要 Node.js 20+。

> **Windows ARM64 源码安装提示**：`cryptg` 官方尚未提供 Windows ARM64 预编译 wheel，`pip install -r requirements.txt` 会用 Rust 从源码编译它，需要本机已安装 Rust 工具链与 MSVC ARM64 生成工具；如果暂时没有 Rust 环境，可使用发布版（发布流程已编译并内置 cryptg），或先跳过 cryptg（`pip install telethon "python-socks[asyncio]" PyYAML tqdm fastapi uvicorn`，此时下载会退回较慢的纯 Python AES 解密）。

```bash
git clone https://github.com/atqiyu/tg-msg-downloader.git
cd tg-msg-downloader

python -m venv .venv
# Windows (Git Bash)
source .venv/Scripts/activate
# Windows (PowerShell)
# .venv\Scripts\Activate.ps1
# Linux/macOS
# source .venv/bin/activate

pip install -r requirements.txt
pip install -e .            # 可选：提供 tgmsg / tgmsg-web 命令
```

### 启动 WebUI（源码）

```bash
# 方式一：使用内置子命令（默认读取当前目录 config.yaml）
python -m tgmsg web

# 安装为可编辑包后
tgmsg-web
tgmsg web
```

首次运行会在当前目录生成/读取 `config.yaml`、`tgmsg.session` 与 `output/`。

Web 服务参数：

```bash
python -m tgmsg web --help

# 指定端口 / 数据目录 / 配置文件
python -m tgmsg web --port 8765 --data-dir D:/tgmsg-data
python -m tgmsg web -c D:/tgmsg-data/config.yaml --data-dir D:/tgmsg-data

# 不自动打开浏览器（服务器/远程终端）
python -m tgmsg web --no-browser

# 端口被占用时默认自动顺延到下一个可用端口；--strict-port 则直接报错
python -m tgmsg web --strict-port
```

开发前端（热更新）：

```bash
# 终端 1：启动后端 API
python -m tgmsg web --no-browser

# 终端 2：启动 Vite 开发服务器（/api 代理到 127.0.0.1:8765）
cd frontend
npm install
npm run dev
```

构建前端静态文件（由 Web 后端直接托管）：

```bash
cd frontend
npm ci
npm run build
# 产物在 frontend/dist，后端自动发现
```

## 配置

复制配置模板：

```bash
cp config.yaml.example config.yaml
```

编辑 `config.yaml`（WebUI 的「设置」页也会读写同一个文件）：

```yaml
api_id: 你的API_ID
api_hash: "你的API_HASH"
session: "tgmsg"
output_dir: "output"
comments_limit: 100
# 可选：代理（Telethon 不会自动使用系统代理；直连超时时填写）
proxy: "socks5://127.0.0.1:7897"
# 可选：每个文件的并行下载连接数（0 = Telethon 原生单连接；默认 8）
connections: 8
```

API 凭证在 <https://my.telegram.org/apps> 申请。首次使用 WebUI 时也可以直接在引导页面填写，不必手动编辑文件。

`proxy` 支持 `socks5://`、`socks5h://`、`socks4://`、`http://`、`https://`，可带用户名密码（如 `socks5://user:pass@127.0.0.1:7897`）；留空表示直连。常见代理客户端（Clash Verge、v2rayN 等）的本地端口填到对应 URL 即可。

也可以使用环境变量（优先级高于配置文件）：

```bash
export TG_API_ID=你的API_ID
export TG_API_HASH=你的API_HASH
export TG_SESSION=tgmsg
export TG_OUTPUT_DIR=output
export TG_PROXY=socks5://127.0.0.1:7897
export TG_CONNECTIONS=8
```

> ⚠️ `config.yaml`、`*.session` 及其临时/附属文件已写入 `.gitignore`，请勿提交到 Git 仓库。
> WebUI 不会完整回显 API Hash 和带认证的代理密码；环境变量不会被自动写入 `config.yaml`。

## WebUI 使用说明

### 首次登录

1. 打开 WebUI，首次使用会进入引导页。
2. 填写 `API ID`、`API Hash`（以及可选代理），点击「保存并继续」。
3. 输入带国际区号的手机号（如 `+8613800138000`），点击「发送验证码」。
4. 在 Telegram 客户端中查看验证码并填写；如果账号开启了两步验证，再输入两步验证密码。
5. 登录成功后进入工作台；session 保存在本地，后续打开无需重新登录。

### 页面与操作

| 页面 | 功能 |
|------|------|
| **下载消息** | 输入消息链接或「聊天 + 消息 ID」，选择视频画质、自动下载相册、评论、仅元数据等选项后提交；消息属于媒体组时默认整组下载（可在选项或弹窗中关闭）；链接模式下可点击「打开消息位置」直接进入对应聊天并定位到该消息；下方实时显示任务进度、速度、剩余时间和结果预览（图片/视频/音频、文件下载、JSON/TXT 元数据） |
| **聊天浏览** | 分页列出当前账号全部聊天/频道/群组/私聊，显示真实头像（无头像时回退为渐变色首字母）；支持关键词搜索（匹配名称、`@用户名`、ID，空格分隔多词需同时命中）、类型过滤、是否包含归档；顶部「打开消息链接」可粘贴链接直接打开对应聊天并定位消息；点击聊天进入消息流 |
| **消息列表** | 按时间正序（早 → 晚）的连续消息流：向上滚动自动加载更早消息、向下滚动自动加载更新消息（也可点击两端按钮）；顶部跳转栏支持输入消息 ID、日期（如 `2026-01-01` 或 `2026-01-01 12:30`）或消息链接快速定位到附近位置，目标消息高亮并自动滚动到视口；显示媒体类型、发送者、文本摘要、浏览/转发/评论提示；图片、视频、贴纸、GIF、网页预览等带封面消息按需加载缩略图（点击缩略图也可打开下载选项）；连续且 `grouped_id` 相同的相册消息合并为一张相册卡片，以网格展示全部缩略图和说明文字；相册在任何分页/上下文窗口边界都会自动补全整组，点击单个缩略图默认仍下载整组相册，也可在弹窗中取消勾选「下载同组相册」只下载当前消息 |
| **下载记录** | 查看全部/进行中/已完成/失败/已取消任务；完整保留全部历史记录（不再截断最近 80 条），支持导出完整 JSON 备份与合并/覆盖导入；支持「选择删除」单条或批量删除记录（勾选后可同时删除任务输出目录与已导出的媒体/元数据文件）；可点击「预览内容」查看完整消息正文与媒体文件（Android 端已导出媒体通过本机代理直接播放），也可重新下载产物 |
| **设置** | 切换深色/浅色主题；修改 API 凭证、代理、并行连接数、默认评论上限、输出目录、session 名称；查看当前账号并退出登录 |

### 打开消息链接与快速跳转

- **打开链接**：在「下载消息」页输入/粘贴消息链接后点击「打开消息位置」，或在「聊天浏览」页的「打开消息链接」输入链接点击「打开并定位」，会进入对应群组/频道/聊天并把目标消息滚动到视野中央（相册会整组高亮显示）。
- **聊天内跳转**：进入任意聊天后，顶部跳转栏支持：
  - **消息 ID**：如 `1470`；若该 ID 已被删除，会定位到它附近最近的消息并提示。
  - **日期/时间**：如 `2026-01-01`、`2026-01-01 12:30`（按本机时区解释），定位到该日期之后的第一条消息附近；早于/晚于全部消息时分别定位到最早/最新消息。
  - **消息链接**：粘贴任意聊天消息链接，若属于当前聊天则直接跳转，否则打开对应聊天并定位。
- 跳转完成后，向上/向下滚动即可按时间顺序继续加载更早/更新的消息；「回到最新」回到聊天末尾并加载最新一批消息。URL 会同步为 `?message_id=...` 或 `?date=...`，刷新页面后仍保持定位。

- 最多同时下载 2 个任务，其余任务排队；下载过程中可在任务卡片上取消。
- 点击任务的「查看详情」可查看完整元数据（`message.json`）、媒体信息、可用视频版本列表和执行日志。
- 聊天头像和消息缩略图均为按需加载（仅页面真正显示时请求 Telegram），后端按聊天/媒体 ID 做有界内存缓存，浏览器也会缓存 1 小时；缩略图下载走单连接原生流程，不会为每张小图建立多条并行连接。
- 相册由 Telethon 消息对象上的 `grouped_id`（`Optional[int]`）标识：同一媒体组的每条消息共享同一个 `grouped_id`，且在消息历史中通常为连续的 ID（Telegram 单个相册最多 10 项）。Telethon 的 `get_messages`/`iter_messages` 返回的是逐条 `Message`，不会自动合并；本项目的 Web 消息接口会在页尾、消息上下文窗口两侧、更新/更早方向加载边界命中相册时继续抓取并补全整组，并把 `grouped_id` 序列化为字符串以避免 JavaScript 64 位整数精度丢失，前端再把连续的同一组消息渲染为一个相册卡片。下载时会读取 `grouped_id` 自动抓取同组全部消息（含所有媒体）并输出 `album.json` / `album.txt`。
- 设置页修改连接相关配置时会重建 Telegram 连接；存在进行中的任务时需先完成或取消任务。
- 聊天消息流的「更新/更早」接口分别使用向新方向抓取（`reverse=True` 的 `offset_id`）和向旧方向 `offset_id` 游标；两个方向都不会把相册拆到不同批次。

### 数据目录与安全

- 默认仅监听 `127.0.0.1`，不会暴露到局域网。
- 后端校验 `Host`、`Origin`、`Sec-Fetch-Site`、`Referer`，拒绝跨站请求和 DNS rebinding；前端页面带 CSP，文件内联预览仅允许安全的图片/视频/音频 MIME（SVG、HTML 等强制作为附件下载并加沙箱 CSP）。
- 文件下载接口只允许访问任务输出目录内的文件，拒绝路径穿越。
- API 不返回完整 API Hash 和带认证的代理 URL（仅返回掩码），用户资料不返回手机号。
- WebUI 启动时会在数据目录创建 `.tgmsg-web.lock` 单实例锁；如果同一数据目录已有实例在运行，会直接报错退出，而不是顺延端口启动第二个实例共用同一个 SQLite session（多个进程同时写 session 会触发 `database is locked`）。
- WebUI 长时间运行遇到代理掉线后，重新连接前会显式 `disconnect()` 旧 Telethon 客户端以释放 SQLite session；若仍遇到 `database is locked`，会自动清理旧连接并重试一次，持续失败时返回中文提示而不是原始 SQLite 错误。
- 打包版数据目录：
  - Windows：`%APPDATA%\tg-msg-downloader`
  - Linux：`${XDG_DATA_HOME:-~/.local/share}/tg-msg-downloader`
- 可用环境变量 `TGMSG_DATA_DIR` 覆盖数据目录；`TGMSG_NO_BROWSER=1` 禁止自动打开浏览器。

> 不要把 `--host` 改为 `0.0.0.0` 后在不可信网络中暴露本服务；本工具没有远程访问认证机制。

## 命令行（CLI）用法

```bash
# 通过消息链接下载
python -m tgmsg https://t.me/channel_name/123
python -m tgmsg https://t.me/c/1234567890/123

# 用户名/ID + 消息 ID
python -m tgmsg channel_name 123
python -m tgmsg "@channel_name" 123
python -m tgmsg -1001234567890 123
python -m tgmsg channel_name:123

# 下载视频的指定画质（默认 original 下载原始文件）
python -m tgmsg https://t.me/channel_name/123 --quality 720p
python -m tgmsg https://t.me/channel_name/123 --quality 480p
python -m tgmsg https://t.me/channel_name/123 --quality worst
python -m tgmsg https://t.me/channel_name/123 --resolution 1080p   # --quality 的别名

# 媒体组相册默认自动整组下载；只下载目标消息本身可显式关闭
python -m tgmsg https://t.me/channel_name/123
python -m tgmsg https://t.me/channel_name/123 --no-album

# 同时导出评论（默认最多 100 条，0 表示不限制）
python -m tgmsg https://t.me/channel_name/123 --comments
python -m tgmsg https://t.me/channel_name/123 --comments --comments-limit 500

# 只保存文本和元数据，不下载媒体
python -m tgmsg https://t.me/channel_name/123 --no-media

# 指定输出目录 / 配置文件 / 代理 / 并行连接数
python -m tgmsg https://t.me/channel_name/123 -o D:/downloads -c my_config.yaml
python -m tgmsg https://t.me/channel_name/123 --proxy socks5://127.0.0.1:7897
python -m tgmsg https://t.me/channel_name/123 --connections 16

# 安静模式 / 调试日志
python -m tgmsg https://t.me/channel_name/123 -q
python -m tgmsg https://t.me/channel_name/123 -v
```

如果通过 `pip install -e .` 安装，也可以直接使用 `tgmsg` 命令替代 `python -m tgmsg`。

> **Windows PowerShell 注意**：在 PowerShell 中，参数开头的 `@` 是 splatting（变量展开）语法，
> 直接写 `@channel_name 123` 会被吞掉用户名。请加引号写成 `"@channel_name" 123`，
> 或者直接省略 `@` 写成 `channel_name 123` / `channel_name:123`。

### 先浏览消息，再按 ID 选择下载

```bash
# 列出最新 20 条消息（终端中会自动进入交互模式）
python -m tgmsg list @channel_name
python -m tgmsg list -1001234567890

# 每页 30 条，从第 2 页开始
python -m tgmsg list @channel_name -n 30 -p 2

# 非交互用法（只打印一页后退出，适合脚本/管道）
python -m tgmsg list @channel_name -n 30 -p 1 --no-interactive
```

交互命令：输入消息 ID 下载；`n` 下一页（更早）；`p` 上一页（更新）；`q` 退出。

### 列出当前账号的所有聊天/频道/群组

```bash
python -m tgmsg chats
python -m tgmsg chats -n 30 -p 2
python -m tgmsg chats -k 推特
python -m tgmsg chats -k "技术 群"
python -m tgmsg chats -k 推特 -t channel
python -m tgmsg chats --no-archived
python -m tgmsg chats -n 30 -p 1 --no-interactive
```

交互命令：当前页序号 / 聊天 ID / `@用户名` / 完整标题打开消息列表；`k 关键词` 搜索（`k` 清除）；`n`/`p` 翻页；`q` 退出。

### 视频画质选择

Telegram 的部分视频消息在主文件（`media.document`）之外，还带有 `alt_documents` 多画质版本（常见为 480p/720p/1080p 的 AV1 和 H.264 MP4，以及 m3u8 播放列表/预览图，后两者不会作为下载选项）。程序会列出这些 MP4 版本，并支持：

| 参数 | 含义 |
|------|------|
| 不指定 / `--quality original` | 下载原始主文件（默认，最高质量） |
| `--quality best` | 等价于优先原始主文件 |
| `--quality worst` | 选择分辨率最低的备用版本（同一分辨率优先 H.264） |
| `--quality 1080p` / `720p` / `480p` / `720` 等 | 选择指定分辨率（按视频短边判定；同一分辨率优先 H.264，兼容性最好；找不到时报错并列出可用分辨率） |

- 选中的备用版本文件名会追加分辨率后缀，例如 `12月19日.mp4` → `12月19日_720p.mp4`，不会覆盖原始文件。
- `message.json` 的 `media` 会反映实际下载的版本（`file_name`、`width`、`height`、`size`、`resolution`、`codec`），并附带 `available_versions` 列出全部可选版本。
- WebUI 的下载页、消息弹窗中同样支持画质选择等选项。

## 输出结构

```
output/
└── {chat_slug}/              # 频道用户名为 chat_slug，否则为 {类型}_{ID}
    └── {message_id}/         # 目标消息 ID
        ├── message.json      # 目标消息的完整元数据
        ├── message.txt       # 目标消息的可读文本
        ├── album.json        # 目标消息属于媒体组（相册）并整组下载时生成：同组全部消息
        ├── album.txt         # 同上，可读相册文本（--no-album 关闭整组下载时不生成）
        ├── comments.json     # 仅 --comments 时生成
        ├── comments.txt      # 仅 --comments 时生成
        └── media/
            ├── {message_id}/
            │   └── xxx.mp4   # 该消息的媒体文件
            └── {other_id}/   # 相册内其他消息的媒体
                └── yyy.jpg
```

### message.json 主要字段

| 字段 | 说明 |
|------|------|
| `id` | 消息 ID |
| `chat_id` / `chat_marked_id` | 聊天内部 ID / 带标记 ID（频道为 `-100...`） |
| `chat_title` / `chat_username` / `chat_type` | 聊天标题、用户名、类型（channel/supergroup/group/private） |
| `link` | 消息链接（公开频道为 `t.me/username/id`，私有频道为 `t.me/c/id/id`） |
| `date` / `edit_date` | 发送时间 / 编辑时间（本地时区 ISO 格式） |
| `sender` | `{id, name, username}` |
| `text` / `text_markdown` | 纯文本 / 保留格式的 Markdown 文本 |
| `is_reply` / `reply_to_msg_id` | 是否回复及被回复消息 ID |
| `forward` | 转发来源信息（名称、来源聊天/用户 ID、来源消息 ID、时间） |
| `media` | 媒体类型、文件名、大小、尺寸、时长、MIME、分辨率、编码、可用版本、网页预览等 |
| `grouped_id` | 媒体组 ID（相册） |
| `views` / `forwards` / `replies_count` | 浏览、转发、评论数 |
| `comments_enabled` / `discussion_channel_id` | 是否有评论区 / 讨论组频道 ID |
| `downloaded_files` | 已下载媒体相对路径列表 |

## 项目结构

```
tg-msg-downloader/
├── tgmsg/
│   ├── __init__.py
│   ├── __main__.py       # python -m tgmsg 入口
│   ├── cli.py            # 命令行参数解析与执行（含 web 子命令入口）
│   ├── browser.py        # CLI 消息分页浏览（tgmsg list）
│   ├── chats.py          # 聊天列表分页/过滤（tgmsg chats）
│   ├── config.py         # 配置加载（config.yaml / 环境变量）
│   ├── links.py          # t.me 链接解析
│   ├── telegram.py       # Telethon 客户端与实体/消息/评论抓取
│   ├── downloader.py     # 下载流程、进度回调与文件落盘
│   ├── fast_download.py  # cryptg + 多连接并行下载
│   ├── metadata.py       # 消息元数据整理、画质选择与 TXT 格式化
│   ├── utils.py          # 文件名清理、大小格式化
│   └── web/
│       ├── app.py        # FastAPI 应用、API 路由、本地访问防护、SSE、文件服务
│       ├── gateway.py    # 配置/登录/聊天/消息/下载的 Telethon 网关
│       ├── media.py      # 头像/缩略图提取、MIME 识别与内存缓存
│       ├── tasks.py      # 后台下载任务、进度、取消、历史与订阅
│       ├── serializers.py
│       ├── settings.py   # 数据目录与 Web 设置
│       └── server.py     # uvicorn 启动、端口选择、单实例锁、自动打开浏览器
├── frontend/             # React 19 + TypeScript + Vite WebUI
│   ├── src/
│   │   ├── App.tsx / Workspace.tsx / AppContext.tsx
│   │   ├── api.ts / types.ts / format.ts / grouping.ts / styles.css
│   │   ├── components/   # 登录引导、侧边栏、头像/缩略图、任务卡片、详情弹窗、下载选项弹窗
│   │   └── pages/        # 下载、聊天列表、消息浏览、下载记录、设置
│   ├── package.json
│   └── vite.config.ts
├── android/              # Android App（Kotlin + WebView + 内置 proot Linux 运行环境）
│   ├── app/              # Gradle 应用模块（Kotlin 源码、资源、jniLibs；assets 由脚本生成）
│   ├── native/           # PDEATHSIG 启动器源码与 proot 重建脚本
│   ├── scripts/          # rootfs / 后端 payload / assets 构建脚本
│   ├── payload-requirements.txt
│   └── README.md         # Android 架构、构建、签名与测试说明
├── packaging/
│   ├── build.py          # PyInstaller 构建脚本（Windows/Linux 通用）
│   ├── entrypoint.py
│   ├── make_icon.py
│   ├── assets/           # PNG / ICO 图标
│   ├── windows/          # Inno Setup 安装脚本、便携包脚本、README
│   └── linux/            # tar.gz / .deb 打包脚本、install.sh、README
├── .github/workflows/
│   ├── ci.yml            # Windows/Linux × x64/ARM64 测试、前端构建与 Android 构建
│   └── release.yml       # 打 tag 自动构建桌面四平台 + Android APK 并发布 GitHub Release
├── tests/                # 单元测试（CLI、元数据、下载流程、Web API、任务、网关）
├── config.yaml.example
├── requirements.txt / requirements-dev.txt
├── pyproject.toml
└── README.md
```

## 开发与测试

```bash
pip install -r requirements-dev.txt   # 含 httpx、pyinstaller 等开发依赖

# Python 单元/接口测试（覆盖 CLI、链接解析、配置、元数据、下载流程、Web API、任务状态机、网关）
python -m unittest discover -s tests -v

# 前端类型检查与生产构建
cd frontend
npm ci
npm run build

# Android Kotlin 单元测试（需先生成 assets，完整步骤见 android/README.md）
cd android && ./gradlew testDebugUnitTest
```

### 本地打包

```bash
# 1. 构建前端
cd frontend && npm ci && npm run build && cd ..

# 2. 用 PyInstaller 生成独立可执行目录 dist/pyinstaller/tgmsg-web/
#    Windows ARM64 需在 ARM64 设备/原生 ARM64 Python 上执行；Linux 同理。
python packaging/build.py

# 3a. Windows：按当前 Python 架构生成便携 zip；安装 Inno Setup 后同时生成安装程序
#     x64 → *-windows-x64*；ARM64 → *-windows-arm64*（可用 TGMSG_ARCH=x64|arm64 覆盖）
python packaging/windows/package.py

# 3b. Linux：按 uname -m 自动生成 x64 或 arm64 的 tar.gz（含 install.sh）和 .deb
bash packaging/linux/package.sh
```

### 发布新版本

1. 修改 `tgmsg/__init__.py`、`pyproject.toml`、`frontend/package.json`（以及 `package-lock.json`）中的版本号并提交。
2. 推送标签：`git tag v0.9.3 && git push origin v0.9.3`。
3. GitHub Actions 会运行测试，并在 `windows-latest`、`windows-11-arm`、`ubuntu-22.04`、`ubuntu-22.04-arm` 上原生构建、对冻结构建做冒烟测试，然后自动创建 GitHub Release，上传：
   - `tg-msg-downloader-setup-<版本>-windows-x64.exe` / `...-windows-arm64.exe`（Windows 一键安装程序）
   - `tgmsg-web-<版本>-windows-x64-portable.zip` / `...-windows-arm64-portable.zip`（Windows 便携版）
   - `tgmsg-web_<版本>_amd64.deb` / `tgmsg-web_<版本>_arm64.deb`（Linux 一键安装包）
   - `tgmsg-web-<版本>-linux-x64.tar.gz` / `...-linux-arm64.tar.gz`（Linux 便携包，内含 `install.sh`）
   - `tg-msg-downloader-<版本>-android-arm64.apk`（Android arm64 独立 APK；正式签名需配置 `ANDROID_KEYSTORE_BASE64` 等 Secrets，未配置时回退 debug 签名）

## 常见问题

### 1. 首次运行需要登录

CLI 会提示输入手机号和验证码；WebUI 提供浏览器内引导登录。登录状态保存在 `tgmsg.session`，删除该文件可重新登录。退出登录会尝试注销 Telegram 远端会话并清理本地 session 文件；若此时网络异常导致远端注销失败，WebUI 会提示你到 Telegram「设备」中手动移除。

### 2. 私有频道链接 `t.me/c/...` 提示无法获取聊天

Telethon 解析数字 ID 依赖会话中的实体缓存。程序会自动刷新一次对话列表后重试；仍失败时请确认：

- 当前账号**已加入**该频道/超级群
- 链接中的频道 ID 和消息 ID 正确
- 当前账号有权查看该消息（未被限制/封禁）

### 3. 评论为什么是空的？

评论接口只对广播频道及其关联讨论组有效；普通群、私聊或未开启评论的帖子不会返回评论。程序会给出警告并保存空的评论文件。

### 4. 为什么某些媒体没有下载文件？

投票（poll）、位置（location）、游戏（game）等媒体没有可下载文件，只在 `message.json` / `message.txt` 中记录元数据。网页预览如果包含图片或文档会尝试下载，纯链接预览则只保存网页信息。

### 5. 连接 Telegram 超时（`Attempt N at connecting failed: TimeoutError`）

Telethon 是直接连接 Telegram 数据中心的 IP（如 `149.154.167.51:443`），**不会读取浏览器/Windows 系统代理**。如果在需要代理的网络环境下使用，请二选一：

- 在 `config.yaml` 中设置 `proxy: "socks5://127.0.0.1:7897"`（端口改成你的代理客户端实际监听的混合/HTTP/SOCKS5 端口，例如 Clash Verge 常见是 7897，v2rayN 常见是 10808 或 10809）
- 在 WebUI 登录页的「网络设置」或登录后的「设置」页填写代理；CLI 可使用 `--proxy socks5://127.0.0.1:7897`

确认代理端口可以在 PowerShell 里运行 `netstat -ano | findstr 7897` 查看是否有 `LISTENING`。

### 6. 下载速度很慢

有两个瓶颈，本项目都已处理：

1. **纯 Python AES 解密太慢**：Telethon 没装 `cryptg` 时用纯 Python 实现 AES-IGE 解密，实测只有约 124 KB/s，会直接卡死下载速度。`requirements.txt` 与发布包均已包含 `cryptg`。
2. **Telethon 原生单连接顺序请求**：默认 128KB 分块、单连接，高延迟/代理环境下还会被 RTT 拖慢。本项目已默认启用并行下载（512KB 分块 + 多条 MTProto 连接，`connections: 8`，可用 `--connections 16` 或 `0` 关闭）。

如果两项都已生效仍然慢，再检查代理节点本身到 Telegram 的线路质量，或在 Clash 中切换节点。

### 7. 评论里的媒体会下载吗？

当前版本只保存评论文本和元数据（以及媒体类型），不下载评论中的媒体文件。

### 8. 消息已经被删除/撤回还能下载吗？

不能。Telegram 已删除的消息无法再通过 API 获取。

### 9. Web 版和 CLI 的配置会冲突吗？

两者共用 `config.yaml`、session 与输出目录（源码模式下均在项目当前目录；打包版在用户数据目录）。建议不要同时用 CLI 和 Web 进程操作同一个 session 文件；需要并行使用时可以复制一份数据目录或修改 `session` 名称。WebUI 已通过数据目录单实例锁阻止同时启动多个 WebUI 实例。

### 10. 更新到新版本需要重新登录吗？

不需要。程序文件和用户数据分开存放，覆盖安装/升级只会替换程序文件，原 `config.yaml` 与登录 session 会保留：

- Windows 安装版：程序在 `%LOCALAPPDATA%\Programs\tg-msg-downloader`，数据在 `%APPDATA%\tg-msg-downloader`
- Linux：程序在 `~/.local/share/tgmsg-web`（deb 为 `/opt/tgmsg-web`），数据在 `${XDG_DATA_HOME:-~/.local/share}/tg-msg-downloader`
- 便携版和源码运行的数据同样不会随程序文件替换而删除

更新步骤：

1. 关闭正在运行的程序窗口（不要点击页面里的「退出登录」，那会注销会话并删除 session 文件）。
2. 下载新版并覆盖安装/解压：
   - Windows 安装版：直接运行新版 `setup-*.exe` 覆盖安装；便携版解压覆盖程序目录
   - Linux：重新运行新版包中的 `./install.sh`，或执行 `sudo apt install ./tgmsg-web_<新版本>_<架构>.deb`
3. 启动后会继续读取原来的 `config.yaml` 和 session，无需重新输入验证码。

注意事项：

- 如果旧版使用了自定义 `--data-dir` 或 `TGMSG_DATA_DIR`，更新后要继续使用相同的参数或目录，否则会读不到原 session。
- 如果手动点了「退出登录」、删除了 session 文件，或者该会话已在 Telegram「设备」中被移除，则需要重新验证。
- 换电脑/迁移数据时：先关闭程序，再复制数据目录中的 `config.yaml` 和 `<session 名称>.session`（默认 `tgmsg.session`；如果存在同名的 `-journal` / `-wal` / `-shm` 文件也一并复制）到新位置的数据目录。这些文件包含登录凭证，请勿分享给他人。

### 11. 遇到 `database is locked` 怎么办？

- 先确认没有同时运行多个 `tgmsg-web` 实例（新版会在启动时检测并提示）；同一数据目录只允许运行一个 WebUI。
- 代理短暂掉线后恢复时，新版会在重新连接前显式关闭旧客户端并释放 SQLite session，通常无需手动重启。
- 如果仍然出现该提示，关闭占用同一 session 的进程（包括正在运行的 CLI 或其他 WebUI）后重启应用即可；`tgmsg.session` 本身不会损坏，无需重新登录。

## 说明

- 本项目仅用于下载你有权访问的 Telegram 内容，请遵守 Telegram 服务条款与相关法律法规。
- 相比整体聊天导出工具，本项目聚焦"指定单条消息"；如需批量导出整个群组/频道，可使用配套的 `telegram-dumper` 项目。
