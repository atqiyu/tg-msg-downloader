# tg-msg-downloader Android App

独立 Android 应用（应用名 **TG Message Downloader**，arm64-v8a，最低 Android 8.0 / API 26）：在应用私有目录中内置一份精简 **Ubuntu 22.04 arm64** 根文件系统，通过 `termux/proot` 运行打包好的 Python 后端，主界面使用系统 WebView 加载现有 React WebUI，并附带原生前台服务、下载通知、相册/下载导出、分享链接接收与工具菜单。

## 架构

```text
APK
├─ Kotlin 壳
│  ├─ MainActivity + WebView（127.0.0.1 随机端口 + 每次启动随机 Token）
│  ├─ ContainerService（specialUse 前台服务 + 通知进度/取消 + WakeLock）
│  ├─ NativeBridge（WebUI 内“Android 工具”入口）
│  └─ 初始化/错误页面（进度、重试、重置环境、导出日志）
├─ jniLibs/arm64-v8a
│  ├─ libproot_exec.so        termux/proot 5.1.107.107（NDK r29 构建）
│  ├─ libproot_loader.so      proot loader（PROOT_LOADER，绕过 Android 10+ W^X）
│  └─ libtgmsg_launcher.so    setsid + PR_SET_PDEATHSIG + PID 记录，然后 exec proot
└─ assets
   ├─ rootfs.tgz              精简 Ubuntu 22.04.5 arm64（约 24 MB）
   ├─ payload.tgz             可重定位 CPython 3.12 + 固定版本依赖 + tgmsg 源码 + 前端（约 22 MB）
   └─ manifest.json           版本与 SHA256/大小（构建时生成）
```

运行时目录（`/data/user/0/com.atqiyu.tgmsg/files`）：

- `rootfs/`：解压后的 Ubuntu rootfs
- `app/`：解压后的后端 payload（bind 到 guest `/opt/tgmsg`）
- `data/`：`config.yaml`、Telegram session、`output/`、`download_history.json`（bind 到 `/mnt/tgmsg-data`）。WebUI 中显示的 `/mnt/tgmsg-data/output` 是容器内路径，对应宿主机应用私有目录 `files/data/output`；数据仍保留在应用私有目录，同时通过自定义 `DocumentsProvider`（系统文档提供者「TGMsg 容器存储」，authority `com.atqiyu.tgmsg.documents`）以 SAF 方式向系统文件管理器/MT 管理器等暴露，可实时浏览、读取、创建、重命名、删除。下载完成后会自动导出到公共媒体库/下载目录。更新/重置时保留
- `meta/`、`run/`、`logs/`、`tmp/`：资源校验标记、自动导出记录（`auto_export.json`）、PID、动态 `resolv.conf`、应用/容器日志与 proot 临时目录

### 安全设计

- 后端只监听 `127.0.0.1` 随机端口；每次启动生成 24 字节随机 Token（仅通过环境变量传给容器进程，不写入日志）。
- Token 鉴权：首次加载 `/?token=...` 后服务端设置 `HttpOnly; SameSite=Strict` Cookie 并 302 去掉 URL 中的 token；API 也接受 `X-Tgmsg-Token` 请求头（供 Kotlin 原生轮询）；使用 Cookie 的非只读请求还要求 `X-Requested-With: tgmsg-web`。
- WebView 禁用文件访问、禁止混合内容、仅允许 `127.0.0.1/localhost` 明文（`network_security_config.xml`），外部链接交给系统浏览器。Viewport 固定为默认 1x：`useWideViewPort` + `loadWithOverviewMode` + `textZoom=100`，关闭 `supportZoom`/内置缩放控件，页面 meta 设置 `minimum-scale=maximum-scale=1, user-scalable=no`，CSS 使用 `overflow-x: clip` 与 `touch-action: pan-y`，避免页面被缩放或横向拖动出边界。
- 主题：WebUI 支持深色/浅色切换，Android 端通过 `TgmsgAndroid.getTheme/setTheme` 将偏好保存在 SharedPreferences（WebView 随机端口导致 localStorage 无法跨启动持久化），并同步状态栏/导航栏图标明暗、窗口背景与 WebView 背景；启动遮罩保持深色。
- 返回手势与聊天页：Manifest 启用 `enableOnBackInvokedCallback`，Android 13+ 注册 `OnBackInvokedCallback`、低版本使用 `onBackPressed`；返回时先通过 JS 执行 SPA `history.back()`，不可用时回退 `WebView.goBack()` 或最小化任务。`WebView.clearHistory()` 仅在新页面加载前调用（加载后调用会破坏 SPA `history.back()`）。聊天页顶部群组信息栏在移动端为固定粘性顶栏（返回/搜索/刷新始终可见），消息流滚到顶部附近才加载更早消息并保持滚动位置。
- `allowBackup=false`；所有凭证/session 仅在应用私有目录；不申请 `MANAGE_EXTERNAL_STORAGE`。
- 导出文件通过 MediaStore `IS_PENDING` 写入 `Movies/tgmsgdown/<聊天名>/<消息ID>/`（视频）、`Pictures/tgmsgdown/<聊天名>/<消息ID>/`（图片）、`Download/tgmsgdown/<聊天名>/<消息ID>/`（其他文件，含音频、文档与 JSON/TXT 元数据），无需存储权限（Android 10+）；API 26–28 回退公共目录 + MediaScanner 并申请旧存储权限。聊天名经过非法字符清理与长度限制；相册内每个消息的媒体进入各自的消息 ID 目录。
- 前台服务每 1.5 秒轮询任务列表，新完成的任务会自动把全部输出文件导出到上述公共目录；`meta/auto_export.json` 记录已导出项以避免重复。升级后首次运行只把已有历史任务记为基线、不批量导出旧文件；导出失败最多重试 3 次并写入应用日志。
- 已导出媒体预览：私有副本删除后，`MediaPreviewServer` 在 `127.0.0.1` 随机端口启动带进程级随机 Token 的回环 HTTP 服务，仅解析 Movies/Pictures/Download/tgmsgdown 下的 MediaStore 文件，支持 Range 请求（视频拖动/分段加载）；WebView 通过 `TgmsgAndroid.mediaUrl()`/`openMedia()` 在消息预览弹窗和任务卡片中内联播放或调用系统播放器。
- 完整下载记录：后端不再只保留最近 80 条，前端通过 `/api/tasks?limit=0` 加载全部记录；`GET /api/history/export` 导出完整 JSON，`POST /api/history/import?mode=merge|replace` 支持合并或覆盖导入；Android WebView 实现了 `onShowFileChooser`，可通过系统文件选择器导入 JSON。
- 删除记录：`POST /api/history/delete` 支持单条/批量删除（进行中的任务会跳过）；可选择 `delete_files=true` 同时删除任务私有输出目录，返回 `exported_locations` 后 Android 端通过 `TgmsgAndroid.deleteExportedMedia()` 逐个删除 MediaStore 中已导出的媒体与元数据文件（并尽力清理空目录）；Web 端在下载记录页提供「选择删除」多选模式与二次确认。
- 媒体文件导出成功后，App 会调用本地 API 标记该 artifact 为已导出并删除私有目录中的媒体副本，因此长期只保留公共目录中的一份（元数据 JSON/TXT 体积很小，仍保留在私有目录供 WebUI 使用，同时记录其公共导出位置以便删除记录时一并清理）；WebUI 结果卡片对已导出媒体显示“已导出：路径”徽标，并通过上述回环代理继续提供内联预览/全屏播放与“打开”系统查看器入口。导出回传覆盖媒体与元数据全部 artifacts，删除记录勾选“同时删除附带下载的内容文件”时两端文件都会清除。
- 下载性能：`fast_download` 从消息的 Document/Photo 读取目标 DC 并直接传给并行下载器（避免每个文件先请求错误 DC 再迁移重试），相册任务在整个任务期间复用同一组 MTProto 并行连接（连接池），不会每个文件重新建立 8 条连接和重复导出授权；容器日志会记录 `并行下载连接: DC N，X 条（复用 R，新建 N-R）`。

### 生命周期与清理

- 单个长期 proot 进程在 `specialUse` 前台服务中运行，下载期间持有 `PARTIAL_WAKE_LOCK`，通知显示进度并支持“取消当前任务 / 退出服务 / 打开”。
- 启动器设置 `PR_SET_PDEATHSIG=SIGKILL` 并 `setsid()`；proot 使用 `--kill-on-exit`（`PTRACE_O_EXITKILL`）。应用进程被杀时 proot 与 guest Python 一并退出；测试已验证 `force-stop`/`kill -9` 无残留。
- 服务 `START_STICKY` 被系统回收后自动重启；空闲且从最近任务划掉 App 时自动停止服务并终止容器。
- 首次启动/资源版本变化时校验 SHA256、解压到临时目录并原子替换；`data/` 始终保留；支持原生菜单“重置运行环境”（保留配置与登录会话）。

### 原生功能

- 接收系统分享的 `t.me` / `tg://` 文本，自动预填到“下载消息”输入框。
- WebUI 内文件下载由 WebView `DownloadListener` 接管，带 Token 拉取并导出到系统媒体库/下载目录（手动下载后同样会标记已导出并删除私有媒体副本）；非任务文件（如完整下载记录 JSON）导出到 `Download/tgmsgdown/` 根目录。正常完成后自动导出，手动点击作为再次保存或单独下载元数据文件的入口。
- **Android 工具入口**：登录后位于顶部导航栏（桌面宽度为侧边栏）的扳手图标「Android 工具」；登录页在右上角显示「工具」胶囊按钮，并另有深色/浅色主题切换按钮。打开底部卡片式工具面板（ScrollView 可滚动），按“服务 / 登录会话 / 配置与存储 / 系统”分组提供：重启服务、导出日志、查看配置、导出配置、容器存储、导出/导入登录会话、通知权限、电池与保活、系统下载目录、关于、重置运行环境、退出服务并关闭。弹窗与密码框使用与 WebUI 类似的深色样式。
- **配置文件查看/导出**：`config.yaml` 可在 Android 工具中直接查看（等宽字体、可复制内容）并导出到 `Download/tgmsgdown/tgmsg-config-YYYYMMDD-HHmm.yaml`（导出前提示包含 API 凭证）；配置导出使用 MediaStore `IS_PENDING` 并回读实际文件名，避免扩展名被改写。
- **容器存储 SAF 提供者**：`ContainerDocumentsProvider`（authority `com.atqiyu.tgmsg.documents`，`android.permission.MANAGE_DOCUMENTS`）把 `files/data` 映射为文档根「TGMsg 容器存储」，支持浏览/搜索/打开/创建/重命名/删除；在系统文件管理器的根目录菜单或支持 SAF 的文件管理器中即可访问，无需申请所有文件访问、也不把数据移动到公共存储。
- **登录会话加密导出/导入**：
  - 导出：设置至少 8 位密码 → 通过系统 SAF 选择保存位置（默认文件名 `tgmsg-session-YYYYMMDD-HHmm.tgmsgbackup`）。导出期间会暂停本地容器，对 `tgmsg.session` 做 SQLite 完整性校验/检查点后，与 `api_id`、`api_hash`、会话名等一并封装并用 **PBKDF2-HMAC-SHA256（210,000 次迭代）+ AES-256-GCM** 加密。
  - 导入：输入备份密码并选择 `.tgmsgbackup` 文件；先校验密码与文件格式，再暂停容器、原子替换 session、更新 `config.yaml`（保留代理/输出目录等其他设置）并重启服务；完成后检查 `/api/status` 是否已授权。备份文件不包含代理地址。
  - 备份等同于账号登录凭据：不要发送给他人；密码丢失无法恢复。同一会话不建议同时在两台设备上使用。

## 本地构建

前置条件：

- JDK 17、Android SDK Platform 36、Build-Tools 36.0.0
- Python 3.10+（构建脚本在 3.14 上验证；CI 使用 3.12；Linux 下若 Python < 3.14 需安装 `zstd` 命令行解压 `.deb`）
- Node.js 22+ / npm
- 仅重新编译 proot/loader 时需要 Android NDK r28+（r29 已验证），仓库已包含预编译产物与 GPL 许可文件

```bash
# 1. 构建前端
cd frontend && npm ci && npm run build && cd ..

# 2. 构建精简 Ubuntu 22.04 arm64 rootfs（首次会下载约 28MB 到 android/build/cache）
python android/scripts/build_rootfs.py

# 3. 构建 Android 后端 payload（可重定位 CPython 3.12 + aarch64 wheels + 当前源码/前端）
python android/scripts/build_payload.py

# 4. 复制到 assets 并生成 manifest.json
python android/scripts/prepare_assets.py

# 5. 运行 Kotlin 单元测试并构建 APK
cd android
./gradlew testDebugUnitTest assembleDebug
# 产物：android/app/build/outputs/apk/debug/app-debug.apk（约 47 MB）
```

环境变量会覆盖 `android/build/cache` 中已缓存的下载文件；构建脚本会校验固定的 SHA256。

### 发布签名

Release 构建默认使用 debug 签名作为本地回退，便于直接安装测试。正式发布请通过环境变量提供持久化 keystore（CI 中对应同名 Secrets）：

| 环境变量 | 说明 |
|---|---|
| `TGMSG_ANDROID_KEYSTORE` | keystore 文件路径 |
| `TGMSG_ANDROID_KEYSTORE_PASSWORD` | keystore 密码 |
| `TGMSG_ANDROID_KEY_ALIAS` | key alias |
| `TGMSG_ANDROID_KEY_PASSWORD` | key 密码 |

```bash
cd android && ./gradlew assembleRelease
# 产物：android/app/build/outputs/apk/release/app-release.apk
```

CI 中 `ANDROID_KEYSTORE_BASE64` Secret 解码为临时 keystore 后设置上述变量。

### 重新编译 proot / loader（可选）

仓库内的 `libproot_exec.so` / `libproot_loader.so` 由 `termux/proot` 提交 `38186ea7fbdd3b2dafdac8c60d441b4933694109` + 静态 `talloc 2.6.0` 使用 NDK r29 构建，`PROOT_UNBUNDLE_LOADER` 为 unbundled 模式，运行时由 `PROOT_LOADER` 指向 `libproot_loader.so`。在 Linux/macOS 上可运行：

```bash
ANDROID_NDK_HOME=/path/to/ndk/29.0.14206865 bash android/native/build_proot.sh
```

`proot` 采用 GPL-2.0-or-later 许可（`PROOT-COPYING` 随二进制保留），源码地址：<https://github.com/termux/proot>。`talloc` 采用 LGPL-3.0-or-later。

## 测试

```bash
# Python 后端测试（含 Token 鉴权）
python -m unittest discover -s tests -v

# 前端类型检查与构建
cd frontend && npm run build

# Android Kotlin 单元测试
cd android && ./gradlew testDebugUnitTest
```

真机回归（Android 14 / OPPO PGJM10）覆盖：

- 首次安装解压进度、WebView 登录/工作台加载、Android 工具入口；
- 真实 Telegram session 读取聊天列表、下载消息/图片、任务进度通知与取消、WakeLock；
- 任务完成后自动导出到 `Pictures|Movies|Download/tgmsgdown/<聊天名>/<消息ID>/`（`atqiyu_test_cloud` 图片与双视频相册实测），媒体导出后私有副本被删除、WebUI 显示“已导出”；容器日志验证相册第二个视频复用已建立的连接且无 DC 迁移重试；
- 分享 `t.me` 链接预填、顶部导航与登录页 Android 工具入口、新底部工具面板、服务重启、重置环境保留 `data/`；
- 登录会话加密导出到 SAF 文件、清空本地登录后通过备份文件 + 密码恢复登录并验证已授权；Kotlin 单测覆盖加密往返、错误密码/篡改文件、配置合并与路径校验；
- 系统返回键 SPA 回退与最小化、后台划掉空闲任务自动停止、`force-stop`/`kill -9` 清理 proot 与 Python 进程。
