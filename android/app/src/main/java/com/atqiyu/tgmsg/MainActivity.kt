package com.atqiyu.tgmsg

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.app.DownloadManager
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.Message
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import android.provider.Settings
import android.util.Log
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.JsResult
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import android.window.OnBackInvokedDispatcher
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private lateinit var runtime: ContainerRuntime
    private lateinit var rootView: View
    private lateinit var webView: WebView
    private lateinit var overlayScroll: ScrollView
    private lateinit var statusTitle: TextView
    private lateinit var statusDetail: TextView
    private lateinit var progress: ProgressBar
    private lateinit var errorText: TextView
    private lateinit var retryButton: Button
    private lateinit var resetButton: Button
    private lateinit var logsButton: Button

    private val mainHandler = Handler(Looper.getMainLooper())
    private val backgroundExecutor = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "tgmsg-activity-io").apply { isDaemon = true }
    }

    private var pageLoadStarted = false
    private var pageLoaded = false
    private var loadedPort = -1
    private var pageError: String? = null
    private var pendingLink: String? = null
    private var pendingExportPassword: CharArray? = null
    private var pendingImportPassword: CharArray? = null
    private var pendingFileChooser: ValueCallback<Array<Uri>>? = null

    private val runtimeListener = ContainerRuntime.Listener { state ->
        renderState(state)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        runtime = ContainerRuntime.get()
        configureWindow()
        setContentView(R.layout.activity_main)
        bindViews()
        applyWindowInsets()
        setupWebView()
        runtime.addListener(runtimeListener)
        handleShareIntent(intent)
        requestRuntimePermissions()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT,
            ) { handleBackNavigation() }
        }
        renderState(runtime.state)
    }

    override fun onStart() {
        super.onStart()
        // Re-posts the foreground notification (e.g. after notification
        // permission is granted in system settings) and clears task-removed state.
        startForegroundService(
            Intent(this, ContainerService::class.java).setAction(ContainerService.ACTION_REFRESH)
        )
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        if (intent != null) {
            setIntent(intent)
            handleShareIntent(intent)
            startContainerService()
            val state = runtime.state
            if (state is ContainerRuntime.State.Running && pendingLink != null) {
                beginPageLoad(state, pendingLink)
            }
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_NOTIFICATIONS) {
            // Re-post the foreground notification now that permission may be granted.
            startService(Intent(this, ContainerService::class.java).setAction(ContainerService.ACTION_REFRESH))
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        handleBackNavigation()
    }

    private fun handleBackNavigation() {
        if (webView.visibility != View.VISIBLE) {
            moveTaskToBack(true)
            return
        }
        webView.evaluateJavascript(BACK_SCRIPT) { value ->
            if (value == "true") return@evaluateJavascript
            mainHandler.post {
                if (webView.canGoBack()) {
                    webView.goBack()
                } else {
                    moveTaskToBack(true)
                }
            }
        }
    }

    override fun onDestroy() {
        pendingExportPassword?.fill('\u0000')
        pendingImportPassword?.fill('\u0000')
        pendingExportPassword = null
        pendingImportPassword = null
        pendingFileChooser?.onReceiveValue(null)
        pendingFileChooser = null
        runtime.removeListener(runtimeListener)
        backgroundExecutor.shutdownNow()
        try {
            webView.stopLoading()
            webView.removeJavascriptInterface(BRIDGE_NAME)
            webView.destroy()
        } catch (_: Exception) {
            // ignore
        }
        super.onDestroy()
    }

    private fun configureWindow() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.setDecorFitsSystemWindows(false)
            window.statusBarColor = Color.TRANSPARENT
            window.navigationBarColor = Color.TRANSPARENT
            window.isNavigationBarContrastEnforced = false
        } else {
            @Suppress("DEPRECATION")
            window.statusBarColor = getColor(R.color.bg)
            @Suppress("DEPRECATION")
            window.navigationBarColor = getColor(R.color.bg)
        }
    }

    private fun applyWindowInsets() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return
        rootView.setOnApplyWindowInsetsListener { view, insets ->
            val bars = insets.getInsets(
                WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
            )
            val ime = insets.getInsets(WindowInsets.Type.ime())
            view.setPadding(
                bars.left,
                bars.top,
                bars.right,
                maxOf(bars.bottom, ime.bottom),
            )
            insets
        }
        rootView.requestApplyInsets()
    }

    private fun bindViews() {
        rootView = findViewById(R.id.root)
        webView = findViewById(R.id.web_view)
        overlayScroll = findViewById(R.id.overlay_scroll)
        statusTitle = findViewById(R.id.status_title)
        statusDetail = findViewById(R.id.status_detail)
        progress = findViewById(R.id.progress)
        errorText = findViewById(R.id.error_text)
        retryButton = findViewById(R.id.btn_retry)
        resetButton = findViewById(R.id.btn_reset)
        logsButton = findViewById(R.id.btn_logs)

        retryButton.setOnClickListener { onRetryClicked() }
        resetButton.setOnClickListener { confirmResetEnvironment() }
        logsButton.setOnClickListener { exportLogs() }
    }

    private fun setupWebView() {
        webView.setBackgroundColor(getColor(R.color.bg))
        if (BuildConfig.DEBUG) {
            WebView.setWebContentsDebuggingEnabled(true)
        }
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            // Keep the WebUI at the default 1x responsive layout: no pinch/double-tap
            // zoom or overview scaling that would shrink/shift the interface.
            useWideViewPort = true
            loadWithOverviewMode = true
            setSupportZoom(false)
            builtInZoomControls = false
            displayZoomControls = false
            textZoom = 100
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            javaScriptCanOpenWindowsAutomatically = false
            mediaPlaybackRequiresUserGesture = true
            loadsImagesAutomatically = true
            cacheMode = WebSettings.LOAD_DEFAULT
            safeBrowsingEnabled = true
        }
        webView.overScrollMode = View.OVER_SCROLL_NEVER
        webView.isHorizontalScrollBarEnabled = false
        webView.isVerticalScrollBarEnabled = false
        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(webView, false)
        }
        webView.addJavascriptInterface(NativeBridge(), BRIDGE_NAME)
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                val scheme = uri.scheme?.lowercase().orEmpty()
                if (scheme == "about" || scheme == "data" || scheme == "blob") return false
                if (isLocalUrl(uri)) return false
                openExternal(uri)
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                if (runtime.state is ContainerRuntime.State.Running && pageLoadStarted) {
                    pageLoaded = true
                    pageError = null
                    renderState(runtime.state)
                }
                super.onPageFinished(view, url)
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?,
            ) {
                if (request?.isForMainFrame == true) {
                    pageLoaded = false
                    pageError = error?.description?.toString()?.takeIf { it.isNotBlank() }
                        ?: "无法加载本地 WebUI"
                    mainHandler.post {
                        if (runtime.state is ContainerRuntime.State.Running) renderState(runtime.state)
                    }
                }
                super.onReceivedError(view, request, error)
            }
        }
        webView.webChromeClient = object : WebChromeClient() {
            override fun onJsAlert(
                view: WebView?,
                url: String?,
                message: String?,
                result: JsResult?,
            ): Boolean {
                showJsDialog(message.orEmpty(), null, result)
                return true
            }

            override fun onJsConfirm(
                view: WebView?,
                url: String?,
                message: String?,
                result: JsResult?,
            ): Boolean {
                showJsDialog(message.orEmpty(), "取消", result)
                return true
            }

            override fun onConsoleMessage(message: android.webkit.ConsoleMessage?): Boolean {
                if (BuildConfig.DEBUG && message != null) {
                    Log.d("TgmsgWeb", "${message.message()} (${message.sourceId()}:${message.lineNumber()})")
                }
                return true
            }

            override fun onShowFileChooser(
                view: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?,
            ): Boolean {
                pendingFileChooser?.onReceiveValue(null)
                pendingFileChooser = filePathCallback
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false)
                }
                return try {
                    startActivityForResult(intent, REQUEST_FILE_CHOOSER)
                    true
                } catch (_: Exception) {
                    pendingFileChooser?.onReceiveValue(null)
                    pendingFileChooser = null
                    false
                }
            }

            override fun onCreateWindow(
                view: WebView?,
                isDialog: Boolean,
                isUserGesture: Boolean,
                resultMsg: Message?,
            ): Boolean {
                // Open target=_blank links in the system browser instead of
                // spawning a new WebView window.
                val transport = resultMsg?.obj as? WebView.WebViewTransport ?: return false
                val helper = WebView(this@MainActivity)
                helper.webViewClient = object : WebViewClient() {
                    override fun shouldOverrideUrlLoading(
                        helperView: WebView?,
                        request: WebResourceRequest?,
                    ): Boolean {
                        request?.url?.let { openExternal(it) }
                        helperView?.destroy()
                        return true
                    }
                }
                transport.webView = helper
                resultMsg.sendToTarget()
                return true
            }
        }
        webView.setDownloadListener { url, _, contentDisposition, mimetype, _ ->
            handleWebDownload(url, contentDisposition, mimetype)
        }
        applyWebTheme(currentTheme())
    }

    private fun showJsDialog(message: String, negativeLabel: String?, result: JsResult?) {
        if (isFinishing || isDestroyed) {
            result?.cancel()
            return
        }
        val builder = themedDialog()
            .setMessage(message)
            .setCancelable(false)
            .setPositiveButton(android.R.string.ok) { _, _ -> result?.confirm() }
        if (negativeLabel != null) {
            builder.setNegativeButton(negativeLabel) { _, _ -> result?.cancel() }
        }
        val dialog = builder.create()
        dialog.setOnCancelListener { result?.cancel() }
        dialog.show()
    }

    private fun isLocalUrl(uri: Uri): Boolean {
        val host = uri.host?.lowercase()
        if (uri.scheme != "http" || (host != "127.0.0.1" && host != "localhost")) return false
        val state = runtime.state
        return state is ContainerRuntime.State.Running && uri.port == state.port
    }

    private fun openExternal(uri: Uri) {
        val scheme = uri.scheme?.lowercase()
        if (scheme != "http" && scheme != "https" && scheme != "tg") {
            toast("不支持的链接类型")
            return
        }
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (_: Exception) {
            toast("没有可用于打开该链接的应用")
        }
    }

    private fun handleShareIntent(intent: Intent?) {
        if (intent?.action != Intent.ACTION_SEND) return
        val text = intent.getStringExtra(Intent.EXTRA_TEXT) ?: return
        if (intent.type?.startsWith("text/") != true) return
        val link = extractSharedLink(text)
        if (!link.isNullOrBlank()) {
            pendingLink = link
            AppLogger.i("MainActivity", "received shared target")
        }
        intent.removeExtra(Intent.EXTRA_TEXT)
    }

    private fun extractSharedLink(text: String): String? {
        val trimmed = text.trim()
        if (trimmed.isEmpty()) return null
        val match = LINK_PATTERN.find(trimmed)
        if (match != null) return match.value.trimEnd('.', ',', ';', ')', ']', '，', '。')
        return trimmed.take(MAX_LINK_LENGTH)
    }

    private fun requestRuntimePermissions() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                if (!prefs.getBoolean(KEY_ASKED_NOTIFICATIONS, false)) {
                    prefs.edit().putBoolean(KEY_ASKED_NOTIFICATIONS, true).apply()
                    requestPermissions(
                        arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                        REQUEST_NOTIFICATIONS,
                    )
                }
            }
        }
        if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.P) {
            if (checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
                val prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                if (!prefs.getBoolean(KEY_ASKED_STORAGE, false)) {
                    prefs.edit().putBoolean(KEY_ASKED_STORAGE, true).apply()
                    requestPermissions(
                        arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE),
                        REQUEST_STORAGE,
                    )
                }
            }
        }
    }

    private fun startContainerService() {
        val intent = Intent(this, ContainerService::class.java).setAction(ContainerService.ACTION_START)
        startForegroundService(intent)
    }

    private fun renderState(state: ContainerRuntime.State) {
        when (state) {
            is ContainerRuntime.State.Idle -> {
                hideWebView()
                renderOverlay(
                    title = "正在启动服务",
                    detail = "点击重试以启动本地服务",
                    progressValue = null,
                    indeterminate = false,
                    error = null,
                    showButtons = true,
                    retryLabel = "启动服务",
                    showProgress = false,
                )
            }
            is ContainerRuntime.State.Preparing -> {
                hideWebView()
                renderOverlay(
                    title = state.title,
                    detail = state.detail,
                    progressValue = state.progress,
                    indeterminate = state.progress == null,
                    error = null,
                    showButtons = false,
                )
            }
            is ContainerRuntime.State.Starting -> {
                hideWebView()
                renderOverlay(
                    title = "正在启动服务",
                    detail = state.detail,
                    progressValue = null,
                    indeterminate = true,
                    error = null,
                    showButtons = false,
                )
            }
            is ContainerRuntime.State.Running -> {
                if (loadedPort != state.port) {
                    loadedPort = state.port
                    pageLoaded = false
                    pageLoadStarted = false
                    pageError = null
                }
                if (!pageLoadStarted) {
                    beginPageLoad(state, pendingLink)
                }
                when {
                    pageLoaded && pageError == null -> showWebView()
                    pageError != null -> {
                        hideWebView()
                        renderOverlay(
                            title = "页面加载失败",
                            detail = "无法加载本地 WebUI",
                            progressValue = null,
                            indeterminate = false,
                            error = pageError,
                            showButtons = true,
                            retryLabel = "重新加载",
                            showProgress = false,
                        )
                    }
                    else -> {
                        hideWebView()
                        renderOverlay(
                            title = "正在打开界面",
                            detail = "正在加载 WebUI…",
                            progressValue = null,
                            indeterminate = true,
                            error = null,
                            showButtons = false,
                        )
                    }
                }
            }
            is ContainerRuntime.State.Error -> {
                hideWebView()
                loadedPort = -1
                pageLoadStarted = false
                pageLoaded = false
                renderOverlay(
                    title = state.title,
                    detail = state.message,
                    progressValue = null,
                    indeterminate = false,
                    error = state.logTail.takeIf { it.isNotBlank() },
                    showButtons = true,
                    retryLabel = "重试",
                    showProgress = false,
                )
            }
            is ContainerRuntime.State.Stopped -> {
                hideWebView()
                loadedPort = -1
                pageLoadStarted = false
                pageLoaded = false
                renderOverlay(
                    title = "服务已停止",
                    detail = "点击重试以重新启动本地服务",
                    progressValue = null,
                    indeterminate = false,
                    error = null,
                    showButtons = true,
                    retryLabel = "启动服务",
                    showProgress = false,
                )
            }
        }
    }

    private fun beginPageLoad(state: ContainerRuntime.State.Running, target: String?) {
        val url = runtime.launchUrl(target)
        if (url == null) {
            pageError = "无法获取本地服务访问地址"
            pageLoadStarted = false
            renderState(state)
            return
        }
        pendingLink = null
        pageLoadStarted = true
        pageLoaded = false
        pageError = null
        // Drop stale full-page entries from previous ports/restarts *before*
        // loading the new page. Clearing after load can break SPA history.back().
        webView.stopLoading()
        webView.clearHistory()
        webView.loadUrl(url)
        renderState(state)
    }

    private fun showWebView() {
        overlayScroll.visibility = View.GONE
        webView.visibility = View.VISIBLE
        val light = currentTheme() == "light"
        val background = Color.parseColor(if (light) "#F3F6FB" else "#070B14")
        applyWindowTheme(background, light)
    }

    private fun hideWebView() {
        webView.visibility = View.GONE
        overlayScroll.visibility = View.VISIBLE
        val dark = getColor(R.color.bg)
        rootView.setBackgroundColor(dark)
        applySystemBars(false)
    }

    private fun applyWindowTheme(background: Int, light: Boolean) {
        rootView.setBackgroundColor(background)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            @Suppress("DEPRECATION")
            window.statusBarColor = background
            @Suppress("DEPRECATION")
            window.navigationBarColor = background
        }
        applySystemBars(light)
    }

    private fun currentTheme(): String {
        return getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_THEME, "dark")
            ?.takeIf { it == "light" || it == "dark" }
            ?: "dark"
    }

    private fun applyWebTheme(theme: String, persist: Boolean = false) {
        val light = theme == "light"
        if (persist) {
            getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                .edit()
                .putString(KEY_THEME, if (light) "light" else "dark")
                .apply()
        }
        val background = Color.parseColor(if (light) "#F3F6FB" else "#070B14")
        webView.setBackgroundColor(background)
        if (webView.visibility == View.VISIBLE) {
            applyWindowTheme(background, light)
        }
    }

    private fun applySystemBars(light: Boolean) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val controller = window.insetsController ?: return
            val mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
                WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            controller.setSystemBarsAppearance(if (light) mask else 0, mask)
        } else {
            @Suppress("DEPRECATION")
            var flags = window.decorView.systemUiVisibility
            @Suppress("DEPRECATION")
            flags = if (light) {
                flags or View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
            } else {
                flags and View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR.inv()
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                @Suppress("DEPRECATION")
                flags = if (light) {
                    flags or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
                } else {
                    flags and View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR.inv()
                }
            }
            window.decorView.systemUiVisibility = flags
        }
    }

    private fun renderOverlay(
        title: String,
        detail: String,
        progressValue: Int?,
        indeterminate: Boolean,
        error: String?,
        showButtons: Boolean,
        retryLabel: String = "重试",
        showProgress: Boolean = true,
    ) {
        statusTitle.text = title
        statusDetail.text = detail
        if (showProgress) {
            progress.visibility = View.VISIBLE
            if (indeterminate) {
                progress.isIndeterminate = true
            } else {
                progress.isIndeterminate = false
                progress.progress = (progressValue ?: 0).coerceIn(0, 1000)
            }
        } else {
            progress.visibility = View.GONE
        }
        if (error.isNullOrBlank()) {
            errorText.visibility = View.GONE
            errorText.text = ""
        } else {
            errorText.visibility = View.VISIBLE
            errorText.text = error
        }
        retryButton.visibility = if (showButtons) View.VISIBLE else View.GONE
        retryButton.text = retryLabel
        resetButton.visibility = if (showButtons) View.VISIBLE else View.GONE
        logsButton.visibility = if (showButtons) View.VISIBLE else View.GONE
    }

    private fun onRetryClicked() {
        val state = runtime.state
        if (state is ContainerRuntime.State.Running && pageError != null) {
            pageError = null
            pageLoadStarted = false
            loadedPort = -1
            renderState(state)
        } else {
            runtime.start()
        }
    }

    private fun confirmResetEnvironment() {
        themedDialog()
            .setTitle("重置运行环境？")
            .setMessage("将重新解压内置的 Ubuntu 运行环境与后端程序，已保存的配置、Telegram 登录会话和下载文件会保留。")
            .setNegativeButton("取消", null)
            .setPositiveButton("重置") { _, _ ->
                toast("正在重置运行环境…")
                runtime.resetEnvironment()
            }
            .show()
    }

    private fun handleWebDownload(url: String?, contentDisposition: String?, mimetype: String?) {
        if (url.isNullOrBlank()) return
        val endpoint = runtime.endpoint()
        if (endpoint == null) {
            toast("本地服务未运行，无法下载")
            return
        }
        val (port, token) = endpoint
        val name = FileNames.parseContentDispositionFilename(contentDisposition)
            ?: FileNames.filenameFromUrl(url)
            ?: "文件"
        toast("正在下载 ${FileNames.sanitizeDisplayName(name)}…")
        WebDownloader.download(
            applicationContext,
            port,
            token,
            url,
            contentDisposition,
            mimetype,
        ) { result ->
            result.onSuccess { saved ->
                AppLogger.i("MainActivity", "saved download to ${saved.location}")
                toast("已保存到 ${saved.location}")
            }.onFailure { exc ->
                AppLogger.w("MainActivity", "web download failed", exc)
                toast("下载失败：${exc.message ?: exc.javaClass.simpleName}")
            }
        }
    }

    private fun themedDialog(): AlertDialog.Builder {
        return AlertDialog.Builder(this, R.style.TgmsgAlertDialog)
    }

    private fun manifestVersion(): String {
        return try {
            EnvironmentInstaller(this, AppPaths(this.filesDir)).readManifest().version
        } catch (_: Exception) {
            "?"
        }
    }

    private fun toolsStatusText(): String {
        return when (runtime.state) {
            is ContainerRuntime.State.Running -> "服务运行中"
            is ContainerRuntime.State.Preparing -> "正在准备运行环境"
            is ContainerRuntime.State.Starting -> "正在启动服务"
            is ContainerRuntime.State.Error -> "服务异常"
            is ContainerRuntime.State.Stopped -> "服务已停止"
            is ContainerRuntime.State.Idle -> "服务未运行"
        }
    }

    private fun showAndroidToolsMenu() {
        val dialog = AndroidToolsDialog(
            this,
            toolsStatusText(),
            manifestVersion(),
            object : AndroidToolsDialog.Actions {
                override fun onRestartService() {
                    toast("正在重启服务…")
                    runtime.restart()
                }

                override fun onExportLogs() = exportLogs()
                override fun onViewConfig() = showConfigViewer()
                override fun onExportConfig() = confirmExportConfig()
                override fun onOpenStorage() = openContainerStorage()
                override fun onExportSession() = showExportSessionPasswordDialog()
                override fun onImportSession() = showImportSessionPasswordDialog()
                override fun onNotificationSettings() = openNotificationSettings()
                override fun onBatterySettings() = showBatterySettings()
                override fun onOpenDownloads() = openSystemDownloads()
                override fun onAbout() = showAboutDialog()
                override fun onResetEnvironment() = confirmResetEnvironment()
                override fun onExitService() = exitServiceAndApp()
            },
        )
        dialog.show()
    }

    private fun showExportSessionPasswordDialog() {
        val view = layoutInflater.inflate(R.layout.dialog_session_password, null)
        val warning = view.findViewById<TextView>(R.id.password_warning)
        warning.text =
            "备份包含可登录你 Telegram 账号的会话与 API 凭证，将使用你设置的密码进行 AES-256-GCM 加密。" +
                "密码无法找回，请妥善保管备份文件与密码。"
        val passwordInput = view.findViewById<EditText>(R.id.password_input)
        val confirmInput = view.findViewById<EditText>(R.id.confirm_input)
        val error = view.findViewById<TextView>(R.id.password_error)
        confirmInput.visibility = View.VISIBLE
        val dialog = themedDialog()
            .setTitle("导出登录会话")
            .setView(view)
            .setNegativeButton("取消", null)
            .setPositiveButton("下一步", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val password = passwordInput.text.toString()
                val confirm = confirmInput.text.toString()
                when {
                    password.length < SessionBackup.MIN_PASSWORD_LENGTH ->
                        showPasswordDialogError(error, "密码至少需要 ${SessionBackup.MIN_PASSWORD_LENGTH} 位")
                    password != confirm ->
                        showPasswordDialogError(error, "两次输入的密码不一致")
                    else -> {
                        error.visibility = View.GONE
                        val secret = password.toCharArray()
                        dialog.dismiss()
                        pendingExportPassword?.fill('\u0000')
                        pendingExportPassword = secret
                        launchCreateBackupDocument()
                    }
                }
            }
        }
        dialog.show()
    }

    private fun showImportSessionPasswordDialog() {
        val view = layoutInflater.inflate(R.layout.dialog_session_password, null)
        val warning = view.findViewById<TextView>(R.id.password_warning)
        warning.text =
            "请输入备份文件的加密密码。导入会覆盖当前登录会话并重启本地服务，当前账号的登录态将被替换。"
        val passwordInput = view.findViewById<EditText>(R.id.password_input)
        val confirmInput = view.findViewById<EditText>(R.id.confirm_input)
        val error = view.findViewById<TextView>(R.id.password_error)
        confirmInput.visibility = View.GONE
        val dialog = themedDialog()
            .setTitle("导入登录会话")
            .setView(view)
            .setNegativeButton("取消", null)
            .setPositiveButton("选择备份文件", null)
            .create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val password = passwordInput.text.toString()
                if (password.isEmpty()) {
                    showPasswordDialogError(error, "请输入备份密码")
                    return@setOnClickListener
                }
                error.visibility = View.GONE
                val secret = password.toCharArray()
                dialog.dismiss()
                pendingImportPassword?.fill('\u0000')
                pendingImportPassword = secret
                launchOpenBackupDocument()
            }
        }
        dialog.show()
    }

    private fun showPasswordDialogError(view: TextView, message: String) {
        view.text = message
        view.visibility = View.VISIBLE
    }

    private fun launchCreateBackupDocument() {
        val stamp = OffsetDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmm"))
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "application/octet-stream"
            putExtra(Intent.EXTRA_TITLE, "tgmsg-session-$stamp${SessionBackup.FILE_EXTENSION}")
        }
        try {
            startActivityForResult(intent, REQUEST_EXPORT_SESSION)
        } catch (_: Exception) {
            pendingExportPassword?.fill('\u0000')
            pendingExportPassword = null
            toast("无法打开文件保存界面")
        }
    }

    private fun launchOpenBackupDocument() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
        }
        try {
            startActivityForResult(intent, REQUEST_IMPORT_SESSION)
        } catch (_: Exception) {
            pendingImportPassword?.fill('\u0000')
            pendingImportPassword = null
            toast("无法打开文件选择器")
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        when (requestCode) {
            REQUEST_EXPORT_SESSION -> {
                val password = pendingExportPassword
                pendingExportPassword = null
                val uri = data?.data
                if (resultCode != RESULT_OK || uri == null || password == null) {
                    password?.fill('\u0000')
                    return
                }
                performExportSession(uri, password)
            }
            REQUEST_IMPORT_SESSION -> {
                val password = pendingImportPassword
                pendingImportPassword = null
                val uri = data?.data
                if (resultCode != RESULT_OK || uri == null || password == null) {
                    password?.fill('\u0000')
                    return
                }
                performImportSession(uri, password)
            }
            REQUEST_FILE_CHOOSER -> {
                val callback = pendingFileChooser
                pendingFileChooser = null
                if (callback == null) return
                val uris: Array<Uri>? = if (resultCode == RESULT_OK) {
                    val clip = data?.clipData
                    if (clip != null && clip.itemCount > 0) {
                        Array(clip.itemCount) { index -> clip.getItemAt(index).uri }
                    } else {
                        data?.data?.let { arrayOf(it) }
                    }
                } else {
                    null
                }
                callback.onReceiveValue(uris)
            }
        }
    }

    private fun performExportSession(uri: Uri, password: CharArray) {
        val displayName = queryDisplayName(uri) ?: "备份文件"
        runtime.stopAndRun(
            title = "正在导出登录会话",
            detail = "正在暂停本地服务并加密备份登录态…",
            work = {
                try {
                    SessionBackup.exportToUri(
                        applicationContext,
                        AppPaths(applicationContext.filesDir),
                        uri,
                        password,
                        BuildConfig.VERSION_NAME,
                    )
                } finally {
                    password.fill('\u0000')
                }
            },
            onFinished = { result ->
                password.fill('\u0000')
                result.onSuccess {
                    showInfoDialog(
                        "登录会话已导出",
                        "已加密保存：$displayName\n\n备份包含登录会话与 API 凭证，请妥善保管文件与密码；忘记密码将无法恢复。",
                    )
                }.onFailure { exc ->
                    showErrorDialog("导出登录会话失败", exc.message ?: exc.javaClass.simpleName)
                }
            },
        )
    }

    private fun performImportSession(uri: Uri, password: CharArray) {
        if (backgroundExecutor.isShutdown) {
            password.fill('\u0000')
            return
        }
        backgroundExecutor.execute {
            val result = try {
                Result.success(SessionBackup.decodeFromUri(applicationContext, uri, password))
            } catch (exc: Exception) {
                Result.failure<SessionBackupData>(exc)
            }
            password.fill('\u0000')
            mainHandler.post {
                if (isFinishing || isDestroyed) {
                    result.getOrNull()?.sessionBytes?.fill(0)
                    return@post
                }
                result.onSuccess { backup ->
                    runtime.stopAndRun(
                        title = "正在导入登录会话",
                        detail = "正在恢复登录会话并重启本地服务…",
                        work = {
                            try {
                                SessionBackup.importBackup(AppPaths(applicationContext.filesDir), backup)
                            } finally {
                                backup.sessionBytes.fill(0)
                            }
                        },
                        onFinished = { importResult ->
                            backup.sessionBytes.fill(0)
                            importResult.onSuccess {
                                val authorized = try {
                                    val response = runtime.apiRequest("GET", "/api/status", 2500)
                                    if (response.code == 200) {
                                        org.json.JSONObject(response.body).optBoolean("authorized")
                                    } else {
                                        null
                                    }
                                } catch (_: Exception) {
                                    null
                                }
                                val message = when (authorized) {
                                    true -> "登录会话已导入并通过验证，当前已登录。"
                                    false -> "登录会话已写入，但当前未通过验证，可能需要重新登录。"
                                    null -> "登录会话已写入并重启服务。"
                                }
                                showInfoDialog("导入登录会话成功", message)
                            }.onFailure { exc ->
                                showErrorDialog("导入登录会话失败", exc.message ?: exc.javaClass.simpleName)
                            }
                        },
                    )
                }.onFailure { exc ->
                    showErrorDialog("无法读取备份", exc.message ?: "密码错误或备份文件已损坏")
                }
            }
        }
    }

    private fun queryDisplayName(uri: Uri): String? {
        return try {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
                ?.use { cursor ->
                    if (cursor.moveToFirst()) cursor.getString(0) else null
                }
        } catch (_: Exception) {
            null
        }
    }

    private fun configFile(): java.io.File = java.io.File(AppPaths(filesDir).data, "config.yaml")

    private fun showConfigViewer() {
        val file = configFile()
        if (!file.isFile) {
            showInfoDialog("配置文件", "尚未生成 config.yaml，请先完成 Telegram 配置与登录。")
            return
        }
        val content = try {
            file.readText(Charsets.UTF_8)
        } catch (exc: Exception) {
            showErrorDialog("无法读取配置文件", exc.message ?: exc.javaClass.simpleName)
            return
        }
        val density = resources.displayMetrics.density
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding((20 * density).toInt(), (12 * density).toInt(), (20 * density).toInt(), (4 * density).toInt())
        }
        val pathView = TextView(this).apply {
            text = "应用内路径：${file.absolutePath}\n容器内路径：/mnt/tgmsg-data/config.yaml\n容器内路径可通过「容器存储」在文件管理器 / MT 管理器中访问。\n文件包含 API Hash 等敏感信息，请勿分享截图。"
            textSize = 11.5f
            setTextColor(getColor(R.color.muted))
            setLineSpacing(0f, 1.25f)
        }
        val contentView = TextView(this).apply {
            text = content
            typeface = Typeface.MONOSPACE
            textSize = 12f
            setTextColor(getColor(R.color.text))
            setTextIsSelectable(true)
            setLineSpacing(0f, 1.25f)
        }
        val scroll = ScrollView(this).apply {
            addView(contentView)
            setPadding((10 * density).toInt(), (10 * density).toInt(), (10 * density).toInt(), (10 * density).toInt())
            setBackgroundColor(getColor(R.color.surface_2))
        }
        val maxHeight = (resources.displayMetrics.heightPixels * 0.48).toInt()
        container.addView(pathView)
        container.addView(
            scroll,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                maxHeight,
            ).apply { topMargin = (10 * density).toInt() },
        )
        themedDialog()
            .setTitle("配置文件 config.yaml")
            .setView(container)
            .setNegativeButton("关闭", null)
            .setNeutralButton("导出") { _, _ -> confirmExportConfig() }
            .setPositiveButton("复制内容") { _, _ ->
                try {
                    val clipboard = getSystemService(ClipboardManager::class.java)
                    clipboard?.setPrimaryClip(ClipData.newPlainText("config.yaml", content))
                    toast("已复制配置文件内容")
                } catch (_: Exception) {
                    toast("复制失败")
                }
            }
            .show()
    }

    private fun confirmExportConfig() {
        val file = configFile()
        if (!file.isFile) {
            showInfoDialog("导出配置", "尚未生成 config.yaml，请先完成 Telegram 配置与登录。")
            return
        }
        themedDialog()
            .setTitle("导出配置文件？")
            .setMessage("将把 config.yaml 保存到公共下载目录：\nDownload/tgmsgdown/tgmsg-config-YYYYMMDD-HHmm.yaml\n\n文件包含 API Hash 与可能的代理凭据，拥有文件访问权限的其他应用可能读取，请妥善保管。")
            .setNegativeButton("取消", null)
            .setPositiveButton("导出") { _, _ -> exportConfigFile() }
            .show()
    }

    private fun exportConfigFile() {
        if (backgroundExecutor.isShutdown) return
        val file = configFile()
        val content = try {
            file.readText(Charsets.UTF_8)
        } catch (exc: Exception) {
            showErrorDialog("导出配置失败", exc.message ?: exc.javaClass.simpleName)
            return
        }
        backgroundExecutor.execute {
            val result = runCatching {
                val stamp = OffsetDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmm"))
                MediaStoreExporter.saveText(applicationContext, "tgmsg-config-$stamp.yaml", content)
            }
            mainHandler.post {
                if (isFinishing || isDestroyed) return@post
                result.onSuccess { saved ->
                    showInfoDialog(
                        "配置文件已导出",
                        "已保存到：${saved.location}\n\n文件包含 API 凭证，请勿分享给不信任的人。",
                    )
                }.onFailure { exc ->
                    AppLogger.w("MainActivity", "export config failed", exc)
                    showErrorDialog("导出配置失败", exc.message ?: exc.javaClass.simpleName)
                }
            }
        }
    }

    private fun openContainerStorage() {
        val uri = ContainerDocumentsProvider.rootDocumentUri(this)
        themedDialog()
            .setTitle("容器存储")
            .setMessage(
                "容器内 /mnt/tgmsg-data 已通过系统文档提供者「TGMsg 容器存储」暴露，文件仍保存在应用私有目录。\n\n" +
                    "在系统文件管理器或支持 SAF 的 MT 管理器中，从左上角菜单 / 存储位置选择「TGMsg 容器存储」，即可访问 config.yaml、session、output 和 download_history.json。\n\n" +
                    "登录 session 等同于账号凭据，请勿分享给他人。",
            )
            .setNegativeButton("关闭", null)
            .setPositiveButton("打开文件选择器") { _, _ ->
                try {
                    startActivity(
                        Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                            addCategory(Intent.CATEGORY_OPENABLE)
                            type = "*/*"
                            putExtra(DocumentsContract.EXTRA_INITIAL_URI, uri)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        },
                    )
                } catch (_: Exception) {
                    toast("无法打开文件选择器")
                }
            }
            .show()
    }

    private fun showInfoDialog(title: String, message: String) {
        themedDialog()
            .setTitle(title)
            .setMessage(message)
            .setPositiveButton("确定", null)
            .show()
    }

    private fun showErrorDialog(title: String, message: String) {
        themedDialog()
            .setTitle(title)
            .setMessage(message)
            .setNegativeButton("关闭", null)
            .show()
    }

    private fun exportLogs() {
        if (backgroundExecutor.isShutdown) return
        backgroundExecutor.execute {
            val result = runCatching { runtime.exportLogs() }
            mainHandler.post {
                if (isFinishing || isDestroyed) return@post
                result.onSuccess { saved ->
                    themedDialog()
                        .setTitle("日志已导出")
                        .setMessage("已保存到：${saved.location}")
                        .setPositiveButton("分享") { _, _ -> shareSavedFile(saved) }
                        .setNegativeButton("关闭", null)
                        .show()
                }.onFailure { exc ->
                    AppLogger.w("MainActivity", "export logs failed", exc)
                    toast("导出日志失败：${exc.message ?: exc.javaClass.simpleName}")
                }
            }
        }
    }

    private fun shareSavedFile(saved: SavedFile) {
        val uri = saved.uri
        if (uri == null || uri.scheme != "content") {
            toast("日志已保存到 ${saved.location}")
            return
        }
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_STREAM, uri)
            clipData = ClipData.newRawUri("log", uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        try {
            startActivity(Intent.createChooser(send, "分享日志"))
        } catch (_: Exception) {
            toast("没有可用于分享的应用")
        }
    }

    private fun showAboutDialog() {
        val manifestVersion = try {
            EnvironmentInstaller(this, AppPaths(this.filesDir)).readManifest().version
        } catch (_: Exception) {
            "?"
        }
        val stateText = when (val state = runtime.state) {
            is ContainerRuntime.State.Running -> "运行中（127.0.0.1:${state.port}）"
            is ContainerRuntime.State.Preparing -> "正在准备：${state.title}"
            is ContainerRuntime.State.Starting -> "正在启动"
            is ContainerRuntime.State.Error -> "错误：${state.message}"
            else -> "未运行"
        }
        themedDialog()
            .setTitle("关于")
            .setMessage(
                buildString {
                    appendLine("应用版本：${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
                    appendLine("内置后端版本：$manifestVersion")
                    appendLine("服务状态：$stateText")
                    appendLine("系统环境：Ubuntu 22.04 arm64（proot 容器）")
                    appendLine()
                    appendLine("数据仅保存在应用私有目录中；本地 Web 服务只监听 127.0.0.1 并使用随机访问令牌。")
                }.trim()
            )
            .setPositiveButton("确定", null)
            .show()
    }

    private fun openNotificationSettings() {
        try {
            startActivity(
                Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, packageName)
            )
        } catch (_: Exception) {
            try {
                startActivity(
                    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName"))
                )
            } catch (_: Exception) {
                toast("无法打开通知设置")
            }
        }
    }

    private fun showBatterySettings() {
        themedDialog()
            .setTitle("后台保活设置")
            .setMessage("如果希望熄屏或切到后台时继续下载，请在系统设置中允许本应用忽略电池优化，并在系统管家中允许自启动、后台运行。")
            .setNegativeButton("取消", null)
            .setPositiveButton("去设置") { _, _ ->
                val pm = getSystemService(android.os.PowerManager::class.java)
                try {
                    if (pm?.isIgnoringBatteryOptimizations(packageName) == true) {
                        startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                    } else {
                        startActivity(
                            Intent(
                                Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                                Uri.parse("package:$packageName"),
                            )
                        )
                    }
                } catch (_: Exception) {
                    try {
                        startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                    } catch (_: Exception) {
                        toast("无法打开电池优化设置")
                    }
                }
            }
            .show()
    }

    private fun openSystemDownloads() {
        try {
            startActivity(Intent(DownloadManager.ACTION_VIEW_DOWNLOADS))
        } catch (_: Exception) {
            toast("无法打开系统下载目录")
        }
    }

    private fun exitServiceAndApp() {
        runtime.stop()
        stopService(Intent(this, ContainerService::class.java))
        finishAndRemoveTask()
    }

    private fun toast(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show()
    }

    inner class NativeBridge {
        @JavascriptInterface
        fun openMenu() {
            runOnUiThread { showAndroidToolsMenu() }
        }

        @JavascriptInterface
        fun toast(message: String) {
            runOnUiThread { this@MainActivity.toast(message) }
        }

        @JavascriptInterface
        fun shareText(text: String) {
            runOnUiThread {
                val send = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, text)
                }
                try {
                    startActivity(Intent.createChooser(send, "分享"))
                } catch (_: Exception) {
                    toast("没有可用于分享的应用")
                }
            }
        }

        @JavascriptInterface
        fun openUrl(url: String) {
            runOnUiThread {
                try {
                    openExternal(Uri.parse(url))
                } catch (_: Exception) {
                    toast("链接无效")
                }
            }
        }

        @JavascriptInterface
        fun appVersion(): String = BuildConfig.VERSION_NAME

        @JavascriptInterface
        fun getTheme(): String = currentTheme()

        @JavascriptInterface
        fun setTheme(theme: String?) {
            val normalized = if (theme == "light") "light" else "dark"
            runOnUiThread { applyWebTheme(normalized, persist = true) }
        }

        @JavascriptInterface
        fun mediaUrl(location: String?): String? =
            MediaPreviewServer.urlFor(applicationContext, location)

        @JavascriptInterface
        fun openMedia(location: String?): Boolean =
            MediaPreviewServer.openExternally(applicationContext, location)

        @JavascriptInterface
        fun deleteExportedMedia(location: String?): Boolean =
            MediaPreviewServer.deleteExported(applicationContext, location)
    }

    companion object {
        private const val BRIDGE_NAME = "TgmsgAndroid"
        private const val REQUEST_NOTIFICATIONS = 100
        private const val REQUEST_STORAGE = 101
        private const val REQUEST_EXPORT_SESSION = 202
        private const val REQUEST_IMPORT_SESSION = 203
        private const val REQUEST_FILE_CHOOSER = 204
        private const val PREFS_NAME = "tgmsg_native"
        private const val KEY_ASKED_NOTIFICATIONS = "asked_notifications"
        private const val KEY_ASKED_STORAGE = "asked_storage"
        private const val KEY_THEME = "theme"
        private const val MAX_LINK_LENGTH = 2000
        private const val BACK_SCRIPT =
            "(function(){try{var s=window.history.state;" +
                "if(s&&typeof s.idx==='number'&&s.idx>0){window.history.back();return true;}" +
                "return false;}catch(e){return false;}})()"
        private val LINK_PATTERN = Regex(
            """(?:https?://(?:t\.me|telegram\.me|telegram\.dog)/\S+|tg://\S+)""",
            RegexOption.IGNORE_CASE,
        )
    }
}
