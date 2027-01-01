package com.atqiyu.tgmsg

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit

/** Foreground service that keeps the embedded container alive and shows progress. */
class ContainerService : Service() {
    private val runtime by lazy { ContainerRuntime.get() }
    private val mainHandler = Handler(Looper.getMainLooper())
    private val scheduler: ScheduledExecutorService = Executors.newSingleThreadScheduledExecutor { runnable ->
        Thread(runnable, "tgmsg-task-poll").apply { isDaemon = true }
    }
    private val exportExecutor: ExecutorService = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "tgmsg-auto-export").apply { isDaemon = true }
    }
    private val exportPending: MutableSet<String> = ConcurrentHashMap.newKeySet()
    private val exportFailures = ConcurrentHashMap<String, Int>()
    private val exportLedger by lazy {
        AutoExportLedger(File(AppPaths(filesDir).meta, "auto_export.json"))
    }

    private lateinit var notificationManager: NotificationManager
    private var wakeLock: PowerManager.WakeLock? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    private var pollingStarted = false
    private var foregroundStarted = false

    @Volatile
    private var activeCount: Int = 0

    @Volatile
    private var activeTaskId: String? = null

    @Volatile
    private var activeTaskTitle: String? = null

    @Volatile
    private var activePercent: Int? = null

    @Volatile
    private var activeIndeterminate: Boolean = false

    @Volatile
    private var taskRemoved: Boolean = false

    @Volatile
    private var consecutiveFailures: Int = 0

    private val runtimeListener = ContainerRuntime.Listener { state ->
        if (state !is ContainerRuntime.State.Running) {
            clearActiveTaskState()
            // A restarted container has a new port/token; give failed exports a fresh start.
            exportFailures.clear()
        }
        updateNotification()
    }

    override fun onCreate() {
        super.onCreate()
        notificationManager = getSystemService(NotificationManager::class.java)
        createChannel()
        runtime.addListener(runtimeListener)
        val pm = getSystemService(PowerManager::class.java)
        wakeLock = pm?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "tgmsg:download")
        registerNetworkCallback()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                runtime.stop()
                stopForegroundCompat()
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_CANCEL_TASK -> {
                val taskId = intent.getStringExtra(EXTRA_TASK_ID)
                if (!taskId.isNullOrBlank()) {
                    scheduler.execute {
                        try {
                            val encoded = URLEncoder.encode(taskId, "UTF-8")
                            runtime.apiRequest("DELETE", "/api/tasks/$encoded", 3000)
                        } catch (exc: Exception) {
                            AppLogger.w("ContainerService", "取消任务失败", exc)
                        }
                        refreshNotificationOnMain()
                    }
                }
                return START_STICKY
            }
            else -> {
                taskRemoved = false
                ensureForeground()
                // A plain refresh (notification permission, returning to the app)
                // should not silently loop on a persistent startup error.
                if (intent?.action != ACTION_REFRESH || runtime.state !is ContainerRuntime.State.Error) {
                    runtime.start()
                }
                startPolling()
                refreshNotificationOnMain()
                return START_STICKY
            }
        }
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        taskRemoved = true
        AppLogger.i("ContainerService", "task removed, activeCount=$activeCount")
        scheduler.execute {
            var active = activeCount
            if (runtime.state is ContainerRuntime.State.Running) {
                try {
                    val response = runtime.apiRequest("GET", "/api/tasks?limit=30", 2000)
                    if (response.code == 200) active = parseActiveTasks(response.body).count
                } catch (_: Exception) {
                    // Fall back to the last polled count.
                }
            } else {
                active = 0
            }
            if (active == 0 && exportPending.isEmpty()) {
                stopRuntimeAndSelf()
            } else {
                AppLogger.i(
                    "ContainerService",
                    "keeping container alive: active=$active, pendingExports=${exportPending.size}",
                )
            }
        }
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        unregisterNetworkCallback()
        runtime.removeListener(runtimeListener)
        scheduler.shutdownNow()
        exportExecutor.shutdownNow()
        releaseWakeLock()
        runtime.stop()
        super.onDestroy()
    }

    private fun ensureForeground() {
        if (!foregroundStarted) {
            startForegroundCompat(buildNotification())
            foregroundStarted = true
        }
    }

    private fun startForegroundCompat(notification: Notification) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun stopForegroundCompat() {
        if (foregroundStarted) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            foregroundStarted = false
        }
    }

    private fun createChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.service_channel_name),
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = getString(R.string.service_channel_desc)
            setShowBadge(false)
            lockscreenVisibility = Notification.VISIBILITY_PRIVATE
            enableVibration(false)
            setSound(null, null)
        }
        notificationManager.createNotificationChannel(channel)
    }

    private fun openAppIntent(): PendingIntent {
        val intent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        return PendingIntent.getActivity(
            this,
            1,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    private fun stopServiceIntent(): PendingIntent {
        val intent = Intent(this, ContainerService::class.java).setAction(ACTION_STOP)
        return PendingIntent.getService(
            this,
            2,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    private fun cancelTaskIntent(taskId: String): PendingIntent {
        val intent = Intent(this, ContainerService::class.java).apply {
            action = ACTION_CANCEL_TASK
            data = Uri.parse("tgmsg://cancel/$taskId")
            putExtra(EXTRA_TASK_ID, taskId)
        }
        return PendingIntent.getService(
            this,
            3,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }

    private fun buildNotification(): Notification {
        val builder = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_tgmsg)
            .setColor(getColor(R.color.accent))
            .setContentTitle(getString(R.string.service_notification_title))
            .setContentText(getString(R.string.service_notification_ready))
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_SERVICE)
            .setContentIntent(openAppIntent())
            .addAction(0, getString(R.string.action_open), openAppIntent())
            .addAction(0, getString(R.string.action_exit), stopServiceIntent())
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        }
        when (val state = runtime.state) {
            is ContainerRuntime.State.Preparing -> {
                builder.setContentText(state.detail.ifEmpty { state.title })
                val progress = state.progress
                if (progress != null) {
                    builder.setProgress(1000, progress, false)
                } else {
                    builder.setProgress(0, 0, true)
                }
            }
            is ContainerRuntime.State.Starting -> {
                builder.setContentTitle(getString(R.string.service_notification_preparing))
                builder.setContentText(state.detail)
                builder.setProgress(0, 0, true)
            }
            is ContainerRuntime.State.Running -> {
                if (activeCount > 0) {
                    builder.setContentTitle("正在下载 $activeCount 个任务")
                    builder.setContentText(activeTaskTitle ?: "正在下载…")
                    val percent = activePercent
                    if (activeIndeterminate || percent == null) {
                        builder.setProgress(0, 0, true)
                    } else {
                        builder.setProgress(1000, (percent * 10).coerceIn(0, 1000), false)
                    }
                    activeTaskId?.let { taskId ->
                        builder.addAction(0, "取消当前任务", cancelTaskIntent(taskId))
                    }
                } else {
                    builder.setContentTitle(getString(R.string.service_notification_title))
                    builder.setContentText("服务运行中 · 点击打开 WebUI")
                }
            }
            is ContainerRuntime.State.Error -> {
                builder.setContentTitle(getString(R.string.service_notification_error))
                builder.setContentText(state.message)
            }
            else -> {
                builder.setContentText("服务已停止")
            }
        }
        return builder.build()
    }

    private fun refreshNotificationOnMain() {
        mainHandler.post { updateNotification() }
    }

    private fun updateNotification() {
        if (!foregroundStarted) return
        try {
            notificationManager.notify(NOTIFICATION_ID, buildNotification())
        } catch (exc: SecurityException) {
            AppLogger.w("ContainerService", "更新通知失败", exc)
        }
    }

    private fun startPolling() {
        if (pollingStarted) return
        pollingStarted = true
        scheduler.scheduleWithFixedDelay(
            { pollTasks() },
            300,
            POLL_INTERVAL_MS,
            TimeUnit.MILLISECONDS,
        )
    }

    private fun pollTasks() {
        if (runtime.state !is ContainerRuntime.State.Running) {
            consecutiveFailures = 0
            if (activeCount > 0) {
                clearActiveTaskState()
                refreshNotificationOnMain()
            }
            return
        }
        val response = try {
            runtime.apiRequest("GET", "/api/tasks?limit=30", 2500)
        } catch (exc: IOException) {
            consecutiveFailures++
            if (consecutiveFailures >= 3) runtime.reportHealthFailure()
            return
        }
        if (response.code != 200) {
            consecutiveFailures++
            if (consecutiveFailures >= 3) runtime.reportHealthFailure()
            return
        }
        consecutiveFailures = 0
        queueAutoExports(response.body)
        val parsed = try {
            parseActiveTasks(response.body)
        } catch (exc: Exception) {
            AppLogger.w("ContainerService", "解析任务列表失败", exc)
            return
        }
        val changed = parsed.count != activeCount ||
            parsed.id != activeTaskId ||
            parsed.title != activeTaskTitle ||
            parsed.percent != activePercent ||
            parsed.indeterminate != activeIndeterminate
        activeCount = parsed.count
        activeTaskId = parsed.id
        activeTaskTitle = parsed.title
        activePercent = parsed.percent
        activeIndeterminate = parsed.indeterminate
        if (parsed.count > 0) acquireWakeLock() else releaseWakeLock()
        if (changed) refreshNotificationOnMain()
        if (taskRemoved && parsed.count == 0 && exportPending.isEmpty()) {
            stopRuntimeAndSelf()
        }
    }

    /** Queues MediaStore export for artifacts of newly completed tasks. */
    private fun queueAutoExports(body: String) {
        val skipped = exportFailures.filterValues { it >= MAX_EXPORT_ATTEMPTS }.keys
        val candidates = try {
            exportLedger.plan(body, exportPending, skipped)
        } catch (exc: Exception) {
            AppLogger.w("ContainerService", "自动导出计划失败", exc)
            return
        }
        for (artifact in candidates) {
            if (!exportPending.add(artifact.key)) continue
            exportExecutor.execute { runAutoExport(artifact) }
        }
    }

    private fun runAutoExport(artifact: AutoExportArtifact) {
        try {
            val endpoint = runtime.endpoint() ?: throw IOException("本地服务未运行")
            val (port, token) = endpoint
            val saved = WebDownloader.saveToMediaStore(
                applicationContext,
                port,
                token,
                artifact.url,
                null,
                artifact.mime,
                artifact.subFolder,
            )
            var privateCopyRemoved = true
            if (artifact.kind == "media") {
                privateCopyRemoved = ExportTarget.markExported(
                    port,
                    token,
                    artifact.taskId,
                    artifact.path,
                    saved.location,
                )
                if (!privateCopyRemoved) {
                    AppLogger.w("ContainerService", "已导出但未能删除私有副本 ${artifact.path}")
                }
            }
            exportLedger.markExported(artifact.key)
            exportFailures.remove(artifact.key)
            AppLogger.i(
                "ContainerService",
                "自动导出 ${artifact.name} -> ${saved.location}" +
                    if (privateCopyRemoved) "" else "（私有副本待清理）",
            )
        } catch (exc: Exception) {
            val attempts = exportFailures.merge(artifact.key, 1, Int::plus) ?: 1
            AppLogger.w("ContainerService", "自动导出失败 ${artifact.name}（第 $attempts 次）", exc)
        } finally {
            exportPending.remove(artifact.key)
        }
    }

    private fun parseActiveTasks(body: String): ActiveTasks {
        val root = JSONObject(body)
        val array = root.optJSONArray("tasks") ?: JSONArray()
        var count = 0
        var selected: JSONObject? = null
        for (index in 0 until array.length()) {
            val task = array.optJSONObject(index) ?: continue
            val status = task.optString("status")
            if (status != "running" && status != "queued") continue
            count++
            if (selected == null) {
                selected = task
            } else if (status == "running" && selected.optString("status") != "running") {
                selected = task
            }
        }
        if (selected == null) return ActiveTasks(0, null, null, null, false)
        val id = selected.optString("id").takeIf { it.isNotBlank() }
        val status = selected.optString("status")
        val request = selected.optJSONObject("request")
        val target = request?.optString("target")?.trim().orEmpty().ifEmpty { "消息下载" }
        val progress = selected.optJSONObject("progress")
        val percent = progress?.optDouble("percent", Double.NaN)?.takeIf { !it.isNaN() }?.toInt()
        val stage = progress?.optString("stage").orEmpty()
        val fileName = progress?.optString("file_name")?.trim().orEmpty()
        val title = when {
            status == "queued" -> "排队中 · $target"
            stage == "downloading" && fileName.isNotEmpty() -> "正在下载 $fileName"
            status == "running" -> "正在处理 $target"
            else -> target
        }
        val indeterminate = status == "queued" || percent == null
        return ActiveTasks(count, id, title, percent, indeterminate)
    }

    private data class ActiveTasks(
        val count: Int,
        val id: String?,
        val title: String?,
        val percent: Int?,
        val indeterminate: Boolean,
    )

    private fun clearActiveTaskState() {
        activeCount = 0
        activeTaskId = null
        activeTaskTitle = null
        activePercent = null
        activeIndeterminate = false
        releaseWakeLock()
    }

    @SuppressLint("WakelockTimeout")
    private fun acquireWakeLock() {
        val lock = wakeLock ?: return
        try {
            if (!lock.isHeld) lock.acquire()
        } catch (exc: Exception) {
            AppLogger.w("ContainerService", "获取 WakeLock 失败", exc)
        }
    }

    private fun releaseWakeLock() {
        val lock = wakeLock ?: return
        try {
            if (lock.isHeld) lock.release()
        } catch (_: Exception) {
            // ignore
        }
    }

    private fun stopRuntimeAndSelf() {
        mainHandler.post {
            AppLogger.i("ContainerService", "stopping service (idle or user exit)")
            runtime.stop()
            stopForegroundCompat()
            stopSelf()
        }
    }

    private fun registerNetworkCallback() {
        if (networkCallback != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                runtime.refreshResolvConf()
            }

            override fun onLinkPropertiesChanged(network: Network, linkProperties: LinkProperties) {
                runtime.refreshResolvConf()
            }
        }
        try {
            cm.registerDefaultNetworkCallback(callback)
            networkCallback = callback
        } catch (exc: Exception) {
            AppLogger.w("ContainerService", "注册网络回调失败", exc)
        }
    }

    private fun unregisterNetworkCallback() {
        val callback = networkCallback ?: return
        networkCallback = null
        try {
            val cm = getSystemService(ConnectivityManager::class.java)
            cm?.unregisterNetworkCallback(callback)
        } catch (_: Exception) {
            // ignore
        }
    }

    companion object {
        const val ACTION_START = "com.atqiyu.tgmsg.action.START"
        const val ACTION_STOP = "com.atqiyu.tgmsg.action.STOP"
        const val ACTION_REFRESH = "com.atqiyu.tgmsg.action.REFRESH"
        const val ACTION_CANCEL_TASK = "com.atqiyu.tgmsg.action.CANCEL_TASK"
        const val EXTRA_TASK_ID = "task_id"
        private const val CHANNEL_ID = "tgmsg_service"
        private const val NOTIFICATION_ID = 1001
        private const val POLL_INTERVAL_MS = 1500L
        private const val MAX_EXPORT_ATTEMPTS = 3
    }
}
