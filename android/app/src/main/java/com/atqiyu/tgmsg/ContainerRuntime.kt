package com.atqiyu.tgmsg

import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.Process as AndroidProcess
import android.util.Base64
import android.util.Log
import java.io.File
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.net.URLEncoder
import java.nio.file.Files
import java.security.SecureRandom
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.concurrent.CancellationException
import java.util.concurrent.CopyOnWriteArraySet
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * Owns the embedded Linux container (proot + Ubuntu rootfs + Python backend).
 * All lifecycle mutations run on a single background thread; observed state is
 * dispatched on the main thread.
 */
class ContainerRuntime private constructor(context: Context) {
    sealed class State {
        data object Idle : State()
        data class Preparing(
            val title: String,
            val detail: String,
            val progress: Int?,
        ) : State()

        data class Starting(val detail: String) : State()
        data class Running(val port: Int) : State()
        data class Error(
            val title: String,
            val message: String,
            val logTail: String = "",
        ) : State()

        data object Stopped : State()
    }

    fun interface Listener {
        fun onStateChanged(state: State)
    }

    private val appContext = context.applicationContext
    private val dirs = AppPaths(appContext.filesDir)
    private val installer = EnvironmentInstaller(appContext, dirs)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val listeners = CopyOnWriteArraySet<Listener>()
    private val generation = AtomicLong(0)
    private val lifecycle = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "tgmsg-lifecycle").apply { isDaemon = true }
    }
    private val secureRandom = SecureRandom()

    @Volatile
    var state: State = State.Idle
        private set

    @Volatile
    private var process: Process? = null

    @Volatile
    private var currentPort: Int = 0

    @Volatile
    private var currentToken: String = ""

    @Volatile
    private var currentPid: Long = 0

    fun addListener(listener: Listener) {
        listeners.add(listener)
        mainHandler.post { listener.onStateChanged(state) }
    }

    fun removeListener(listener: Listener) {
        listeners.remove(listener)
    }

    private fun isCurrent(gen: Long): Boolean = generation.get() == gen

    private fun emit(gen: Long, newState: State) {
        if (!isCurrent(gen)) return
        state = newState
        mainHandler.post {
            if (isCurrent(gen)) {
                for (listener in listeners) listener.onStateChanged(newState)
            }
        }
    }

    fun start() {
        val gen = synchronized(this) {
            if (state is State.Preparing || state is State.Starting || state is State.Running) {
                return
            }
            generation.incrementAndGet()
        }
        lifecycle.execute { runStart(gen) }
    }

    fun stop() {
        val gen = generation.incrementAndGet()
        lifecycle.execute { runStop(emitStopped = true, expectedGeneration = gen) }
    }

    fun restart() {
        generation.incrementAndGet()
        val commandGen = generation.incrementAndGet()
        lifecycle.execute {
            runStop(emitStopped = false, expectedGeneration = commandGen)
            if (isCurrent(commandGen)) runStart(commandGen)
        }
    }

    fun resetEnvironment() {
        generation.incrementAndGet()
        val commandGen = generation.incrementAndGet()
        lifecycle.execute {
            runStop(emitStopped = false, expectedGeneration = commandGen)
            if (!isCurrent(commandGen)) return@execute
            try {
                installer.reset(keepData = true)
            } catch (exc: Exception) {
                AppLogger.e("ContainerRuntime", "重置运行环境失败", exc)
            }
            if (isCurrent(commandGen)) runStart(commandGen)
        }
    }

    /**
     * Stops the container, runs [work] while the session files are quiescent,
     * then restarts the service and invokes [onFinished] on the main thread.
     */
    fun stopAndRun(
        title: String,
        detail: String,
        work: () -> Unit,
        onFinished: (Result<Unit>) -> Unit,
    ) {
        generation.incrementAndGet()
        val commandGen = generation.incrementAndGet()
        lifecycle.execute {
            if (!isCurrent(commandGen)) {
                mainHandler.post { onFinished(Result.failure(CancellationException("操作已取消"))) }
                return@execute
            }
            emit(commandGen, State.Preparing(title, detail, null))
            runStop(emitStopped = false, expectedGeneration = commandGen)
            val result = try {
                work()
                Result.success(Unit)
            } catch (exc: Throwable) {
                AppLogger.w("ContainerRuntime", "maintenance work failed", exc)
                Result.failure(exc)
            }
            if (isCurrent(commandGen)) runStart(commandGen)
            mainHandler.post { onFinished(result) }
        }
    }

    /** Called by the service when connectivity changes. */
    fun refreshResolvConf() {
        try {
            dirs.ensureBaseDirs()
            NetworkConfig.writeResolvConf(appContext, dirs.resolvConf)
        } catch (exc: Exception) {
            AppLogger.w("ContainerRuntime", "刷新 DNS 配置失败", exc)
        }
    }

    fun launchUrl(target: String? = null): String? {
        if (state !is State.Running) return null
        val port = currentPort
        val token = currentToken
        if (port <= 0 || token.isEmpty()) return null
        val encodedToken = URLEncoder.encode(token, "UTF-8")
        val url = StringBuilder("http://127.0.0.1:$port/?token=$encodedToken")
        val trimmedTarget = target?.trim().orEmpty()
        if (trimmedTarget.isNotEmpty()) {
            url.append("&target=").append(URLEncoder.encode(trimmedTarget, "UTF-8"))
        }
        return url.toString()
    }

    fun apiRequest(
        method: String,
        path: String,
        timeoutMs: Int = 3_000,
        body: String? = null,
    ): ApiResponse {
        if (state !is State.Running) throw IOException("本地服务未运行")
        return LocalApi.request(currentPort, currentToken, method, path, timeoutMs, body)
    }

    /** Loopback port and auth token for the in-app download handler. */
    internal fun endpoint(): Pair<Int, String>? {
        if (state !is State.Running) return null
        val port = currentPort
        val token = currentToken
        if (port <= 0 || token.isEmpty()) return null
        return port to token
    }

    fun isProcessAlive(): Boolean {
        val proc = process ?: return false
        return try {
            proc.isAlive
        } catch (_: Exception) {
            false
        }
    }

    fun reportHealthFailure() {
        if (state !is State.Running) return
        val proc = process ?: return
        if (proc.isAlive) return
        val gen = generation.get()
        lifecycle.execute {
            if (!isCurrent(gen) || state !is State.Running || process !== proc) return@execute
            val exit = try {
                proc.exitValue()
            } catch (_: Exception) {
                -1
            }
            process = null
            deletePidFile()
            emit(
                gen,
                State.Error(
                    title = "后台服务已停止",
                    message = "下载服务进程意外退出（exit=$exit）。",
                    logTail = logTail(),
                ),
            )
        }
    }

    fun exportLogs(): SavedFile {
        val now = OffsetDateTime.now()
        val content = buildString {
            appendLine("tg-msg-downloader Android logs")
            appendLine("time: ${now.format(DateTimeFormatter.ISO_OFFSET_DATE_TIME)}")
            appendLine("app: ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
            appendLine("android: ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
            appendLine("device: ${Build.MANUFACTURER} ${Build.MODEL}")
            appendLine("abi: ${Build.SUPPORTED_ABIS.joinToString(",")}")
            appendLine("rootfs marker: ${readMarker(dirs.rootfsMarker)}")
            appendLine("payload marker: ${readMarker(dirs.payloadMarker)}")
            appendLine()
            appendLine("===== container.log =====")
            appendLine(
                if (dirs.containerLog.isFile) dirs.containerLog.readText(Charsets.UTF_8) else "(empty)"
            )
            appendLine()
            appendLine("===== app.log =====")
            appendLine(AppLogger.readAll())
        }
        val stamp = now.format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss"))
        return MediaStoreExporter.saveText(appContext, "tgmsg-logs-$stamp.txt", content)
    }

    private fun runStart(gen: Long) {
        if (!isCurrent(gen)) return
        var launched: Process? = null
        var launchedPid: Long = 0
        try {
            dirs.ensureBaseDirs()
            emit(gen, State.Preparing("正在检查运行环境", "正在检查内置运行环境…", 0))
            installer.installIfNeeded(
                onProgress = { progress ->
                    if (!isCurrent(gen)) throw CancellationException("启动已取消")
                    emit(gen, State.Preparing(progress.title, progress.detail, progress.progress))
                },
                isCancelled = { !isCurrent(gen) },
            )
            if (!isCurrent(gen)) return

            emit(gen, State.Starting("正在启动 Telegram 服务…"))
            killStaleProcess()
            rotateContainerLog()
            NetworkConfig.writeResolvConf(appContext, dirs.resolvConf)
            val port = pickFreePort()
            val token = generateToken()
            val proc = launchProot(port, token)
            val pid = awaitLauncherPid(proc)
            launched = proc
            launchedPid = pid
            synchronized(this) {
                process = proc
                currentPort = port
                currentToken = token
                currentPid = pid
            }
            AppLogger.i(
                "ContainerRuntime",
                "started container pid=$pid port=$port tz=${NetworkConfig.timezoneId()}",
            )

            val deadline = System.currentTimeMillis() + 60_000
            while (true) {
                if (!isCurrent(gen)) {
                    stopProcess(proc, launchedPid)
                    clearProcess(proc)
                    return
                }
                if (!proc.isAlive) {
                    val exit = try {
                        proc.exitValue()
                    } catch (_: Exception) {
                        -1
                    }
                    throw IOException("服务进程提前退出（exit=$exit）")
                }
                if (System.currentTimeMillis() > deadline) {
                    throw IOException("服务启动超时（60 秒）")
                }
                val ready = try {
                    LocalApi.request(port, token, "GET", "/api/health", 1_200).code == 200
                } catch (_: Exception) {
                    false
                }
                if (ready) {
                    emit(gen, State.Running(port))
                    AppLogger.i("ContainerRuntime", "server ready on 127.0.0.1:$port")
                    return
                }
                Thread.sleep(200)
            }
        } catch (_: CancellationException) {
            launched?.let { stopProcess(it, launchedPid) }
            launched?.let { clearProcess(it) }
        } catch (exc: Throwable) {
            AppLogger.e("ContainerRuntime", "container start failed", exc)
            launched?.let { stopProcess(it, launchedPid) }
            launched?.let { clearProcess(it) }
            val tail = logTail()
            if (isCurrent(gen)) {
                val message = exc.message?.trim().orEmpty().ifEmpty { exc.javaClass.simpleName }
                emit(gen, State.Error("服务启动失败", message, tail))
            }
        }
    }

    private fun runStop(emitStopped: Boolean, expectedGeneration: Long) {
        val proc = process
        if (proc != null) {
            val pid = currentPid
            AppLogger.i("ContainerRuntime", "stopping container pid=$pid")
            stopProcess(proc, pid)
            clearProcess(proc)
        } else {
            deletePidFile()
        }
        if (emitStopped && isCurrent(expectedGeneration)) {
            emit(expectedGeneration, State.Stopped)
        }
    }

    private fun clearProcess(proc: Process) {
        synchronized(this) {
            if (process === proc) {
                process = null
                currentPort = 0
                currentToken = ""
                currentPid = 0
            }
        }
        deletePidFile()
    }

    private fun stopProcess(proc: Process, pid: Long) {
        try {
            proc.destroy()
        } catch (exc: Exception) {
            AppLogger.w("ContainerRuntime", "destroy() failed", exc)
        }
        if (!waitForExit(proc, pid, 2_000)) {
            if (pid > 0) {
                try {
                    AndroidProcess.sendSignal(pid.toInt(), AndroidProcess.SIGNAL_KILL)
                } catch (exc: Exception) {
                    AppLogger.w("ContainerRuntime", "SIGKILL pid=$pid failed", exc)
                }
            }
            if (!waitForExit(proc, pid, 1_000)) {
                try {
                    proc.destroyForcibly()
                } catch (exc: Exception) {
                    AppLogger.w("ContainerRuntime", "destroyForcibly() failed", exc)
                }
                waitForExit(proc, pid, 1_000)
            }
        }
        if (pid > 0) {
            try {
                // Ensure no descendant remains in proot's own session/process group.
                AndroidProcess.sendSignal(-pid.toInt(), AndroidProcess.SIGNAL_KILL)
            } catch (_: Exception) {
                // The process group is typically already gone.
            }
        }
        val stillThere = pid > 0 && File("/proc/$pid").exists()
        if (stillThere) {
            AppLogger.w("ContainerRuntime", "container process pid=$pid still exists after stop")
        }
    }

    private fun waitForExit(proc: Process, pid: Long, timeoutMs: Long): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            val reaped = try {
                !proc.isAlive
            } catch (_: Exception) {
                true
            }
            if (reaped && (pid <= 0 || !File("/proc/$pid").exists())) return true
            // If Java reports exit but /proc is a zombie awaiting reap, waitFor() below reaps it.
            if (reaped) {
                try {
                    proc.waitFor(100, TimeUnit.MILLISECONDS)
                } catch (_: Exception) {
                    // ignore
                }
                return !File("/proc/$pid").exists()
            }
            try {
                if (proc.waitFor(100, TimeUnit.MILLISECONDS)) {
                    return pid <= 0 || !File("/proc/$pid").exists()
                }
            } catch (_: Exception) {
                // ignore
            }
        }
        return false
    }

    private fun launchProot(port: Int, token: String): Process {
        val nativeDir = File(appContext.applicationInfo.nativeLibraryDir)
        val launcher = File(nativeDir, "libtgmsg_launcher.so")
        val proot = File(nativeDir, "libproot_exec.so")
        val loader = File(nativeDir, "libproot_loader.so")
        for (file in listOf(launcher, proot, loader)) {
            if (!file.isFile) {
                throw IOException("缺少原生组件: ${file.absolutePath}")
            }
            if (!file.canExecute()) file.setExecutable(true, false)
        }
        if (!dirs.rootfs.isDirectory || !dirs.app.isDirectory) {
            throw IOException("运行环境尚未初始化")
        }
        dirs.prootTmp.mkdirs()
        dirs.resolvConf.parentFile?.mkdirs()
        File(dirs.rootfs, "opt/tgmsg").mkdirs()

        val command = listOf(
            launcher.absolutePath,
            proot.absolutePath,
            "--root-id",
            "--link2symlink",
            "--kill-on-exit",
            "-r", dirs.rootfs.absolutePath,
            "-b", "/dev",
            "-b", "/proc",
            "-b", "/sys",
            "-b", "${dirs.data.absolutePath}:/mnt/tgmsg-data",
            "-b", "${dirs.app.absolutePath}:/opt/tgmsg",
            "-b", "${dirs.resolvConf.absolutePath}:/etc/resolv.conf",
            "-w", "/mnt/tgmsg-data",
            "/opt/tgmsg/python/bin/python3",
            "-m", "tgmsg.web.server",
            "--no-browser",
            "--host", "127.0.0.1",
            "--port", port.toString(),
            "--strict-port",
            "--data-dir", "/mnt/tgmsg-data",
            "--log-level", "info",
        )
        AppLogger.i("ContainerRuntime", "launch: ${command.joinToString(" ")}")
        val builder = ProcessBuilder(command)
        builder.directory(appContext.filesDir)
        builder.redirectErrorStream(true)
        builder.redirectOutput(ProcessBuilder.Redirect.to(dirs.containerLog))
        val env = builder.environment()
        for (key in env.keys.toList()) {
            if (key.startsWith("LD_") || key.startsWith("ANDROID_") ||
                key == "BOOTCLASSPATH" || key.startsWith("ASAN_") || key.startsWith("HWASAN_")
            ) {
                env.remove(key)
            }
        }
        env["PROOT_LOADER"] = loader.absolutePath
        env["PROOT_TMP_DIR"] = dirs.prootTmp.absolutePath
        env["TGMSG_AUTH_TOKEN"] = token
        env["TZ"] = NetworkConfig.timezoneId()
        env["HOME"] = "/mnt/tgmsg-data"
        env["LANG"] = "C.UTF-8"
        env["LC_ALL"] = "C.UTF-8"
        env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        env["SSL_CERT_FILE"] = "/etc/ssl/certs/ca-certificates.crt"
        env["PYTHONUNBUFFERED"] = "1"
        env["TGMSG_PID_FILE"] = dirs.containerPid.absolutePath
        dirs.containerPid.delete()
        return builder.start()
    }

    private fun awaitLauncherPid(proc: Process): Long {
        val deadline = System.currentTimeMillis() + 1_500
        while (System.currentTimeMillis() < deadline) {
            val pid = try {
                if (dirs.containerPid.isFile) {
                    dirs.containerPid.readText(Charsets.UTF_8).trim().toLongOrNull()
                } else {
                    null
                }
            } catch (_: Exception) {
                null
            }
            if (pid != null && pid > 0) return pid
            if (!proc.isAlive) break
            try {
                Thread.sleep(20)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                break
            }
        }
        return 0
    }

    private fun pickFreePort(): Int {
        var lastError: Exception? = null
        repeat(8) {
            try {
                ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { socket ->
                    return socket.localPort
                }
            } catch (exc: Exception) {
                lastError = exc
            }
        }
        throw IOException("无法分配本地端口", lastError)
    }

    private fun generateToken(): String {
        val bytes = ByteArray(24)
        secureRandom.nextBytes(bytes)
        return Base64.encodeToString(
            bytes,
            Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING,
        )
    }

    private fun deletePidFile() {
        try {
            dirs.containerPid.delete()
        } catch (_: Exception) {
            // ignore
        }
    }

    private fun killStaleProcess() {
        val pidFile = dirs.containerPid
        if (!pidFile.isFile) return
        val pid = try {
            pidFile.readText(Charsets.UTF_8).trim().toLong()
        } catch (_: Exception) {
            null
        }
        pidFile.delete()
        if (pid == null || pid <= 0) return
        val cmdline = try {
            File("/proc/$pid/cmdline").readText(Charsets.UTF_8)
        } catch (_: Exception) {
            ""
        }
        if (!cmdline.contains("libproot_exec.so")) return
        AppLogger.w("ContainerRuntime", "killing stale proot pid=$pid")
        try {
            AndroidProcess.sendSignal(-pid.toInt(), AndroidProcess.SIGNAL_KILL)
        } catch (_: Exception) {
            try {
                AndroidProcess.sendSignal(pid.toInt(), AndroidProcess.SIGNAL_KILL)
            } catch (_: Exception) {
                // ignore
            }
        }
        try {
            Thread.sleep(250)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
        }
    }

    private fun rotateContainerLog() {
        val log = dirs.containerLog
        if (!log.isFile) return
        if (log.length() > 1_000_000) {
            val backup = File(log.parentFile, log.name + ".1")
            backup.delete()
            log.renameTo(backup)
        }
        try {
            log.writeText("", Charsets.UTF_8)
        } catch (_: Exception) {
            // ignore
        }
    }

    private fun logTail(): String {
        val tail = AppLogger.readTail(dirs.containerLog, 80)
        return if (tail.length > 4000) tail.takeLast(4000) else tail
    }

    private fun readMarker(file: File): String {
        return try {
            if (file.isFile) file.readText(Charsets.UTF_8).trim() else "(missing)"
        } catch (_: Exception) {
            "(unreadable)"
        }
    }

    companion object {
        @Volatile
        private var instance: ContainerRuntime? = null

        fun init(context: Context): ContainerRuntime {
            return instance ?: synchronized(this) {
                instance ?: ContainerRuntime(context.applicationContext).also { instance = it }
            }
        }

        fun get(): ContainerRuntime {
            return instance ?: error("ContainerRuntime not initialized")
        }
    }
}
