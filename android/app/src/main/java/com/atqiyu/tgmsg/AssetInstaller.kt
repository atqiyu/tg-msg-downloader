package com.atqiyu.tgmsg

import android.content.Context
import android.os.StatFs
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes
import java.security.MessageDigest
import java.util.concurrent.CancellationException

data class AssetComponent(
    val assetName: String,
    val sha256: String,
    val compressedSize: Long,
    val installedSize: Long,
)

data class AssetManifest(
    val schema: Int,
    val version: String,
    val rootfs: AssetComponent,
    val payload: AssetComponent,
)

data class SetupProgress(
    val title: String,
    val detail: String,
    val progress: Int?,
)

class EnvironmentInstaller(
    private val context: Context,
    private val dirs: AppPaths,
) {
    fun readManifest(): AssetManifest {
        val raw = context.assets.open("manifest.json").bufferedReader(Charsets.UTF_8).use {
            it.readText()
        }
        val json = JSONObject(raw)
        val rootfs = json.getJSONObject("rootfs")
        val payload = json.getJSONObject("payload")
        return AssetManifest(
            schema = json.optInt("schema", 1),
            version = json.optString("version", ""),
            rootfs = AssetComponent(
                assetName = rootfs.getString("file"),
                sha256 = rootfs.getString("sha256"),
                compressedSize = rootfs.getLong("size"),
                installedSize = rootfs.getLong("installed_size"),
            ),
            payload = AssetComponent(
                assetName = payload.getString("file"),
                sha256 = payload.getString("sha256"),
                compressedSize = payload.getLong("size"),
                installedSize = payload.getLong("installed_size"),
            ),
        )
    }

    /**
     * Ensures the bundled rootfs and payload are extracted and up to date.
     * Data directory (config/session/output) is never touched.
     */
    fun installIfNeeded(
        onProgress: (SetupProgress) -> Unit,
        isCancelled: () -> Boolean = { false },
    ) {
        dirs.ensureBaseDirs()
        val manifest = readManifest()
        cleanupStaleStaging(dirs, restore = true)

        val rootfsOk = isInstalled(manifest.rootfs, dirs.rootfs, dirs.rootfsMarker) { dir ->
            File(dir, "usr/lib/ld-linux-aarch64.so.1").exists() &&
                File(dir, "usr/bin/env").exists() &&
                File(dir, "etc/ssl/certs/ca-certificates.crt").exists()
        }
        val payloadOk = isInstalled(manifest.payload, dirs.app, dirs.payloadMarker) { dir ->
            File(dir, "python/bin/python3").exists() &&
                File(dir, "python/lib/python3.12/site-packages/tgmsg/web/server.py").exists()
        }
        if (rootfsOk && payloadOk) return

        val pending = ArrayList<Pair<String, AssetComponent>>()
        if (!rootfsOk) pending.add("rootfs" to manifest.rootfs)
        if (!payloadOk) pending.add("payload" to manifest.payload)
        checkFreeSpace(pending)

        val totalWeight = pending.sumOf { it.second.compressedSize.coerceAtLeast(1) }
        var completedWeight = 0L
        for ((key, component) in pending) {
            if (isCancelled()) throw CancellationException("初始化已取消")
            val label = if (key == "rootfs") "Ubuntu 运行环境" else "后端程序"
            val targetDir = if (key == "rootfs") dirs.rootfs else dirs.app
            val marker = if (key == "rootfs") dirs.rootfsMarker else dirs.payloadMarker
            val staging = File(dirs.root, "$key.staging")
            val backup = File(dirs.root, "$key.old")
            deleteTree(staging)

            try {
                onProgress(
                    SetupProgress(
                        title = "正在校验$label",
                        detail = "正在校验内置资源完整性…",
                        progress = overallPercent(completedWeight, 0, totalWeight),
                    )
                )
                verifyAsset(component, isCancelled) { fraction ->
                    onProgress(
                        SetupProgress(
                            title = "正在校验$label",
                            detail = "正在校验内置资源完整性…",
                            progress = overallPercent(
                                completedWeight,
                                (fraction * component.compressedSize * 0.08).toLong(),
                                totalWeight,
                            ),
                        )
                    )
                }
                if (isCancelled()) throw CancellationException("初始化已取消")

                if (!staging.mkdirs()) throw IOException("无法创建临时目录: ${staging.absolutePath}")
                onProgress(
                    SetupProgress(
                        title = "正在解压$label",
                        detail = if (key == "rootfs") {
                            "首次启动需要解压精简 Ubuntu 22.04 环境，请稍候…"
                        } else {
                            "正在准备 Telegram 下载后端与 WebUI…"
                        },
                        progress = overallPercent(
                            completedWeight,
                            (component.compressedSize * 0.08).toLong(),
                            totalWeight,
                        ),
                    )
                )
                context.assets.open(component.assetName).use { raw ->
                    ProgressInputStream(raw, component.compressedSize) { permille ->
                        if (isCancelled()) throw CancellationException("初始化已取消")
                        val done = component.compressedSize * 8 / 100 +
                            component.compressedSize * 92 / 100 * permille / 1000
                        onProgress(
                            SetupProgress(
                                title = "正在解压$label",
                                detail = if (key == "rootfs") {
                                    "正在解压精简 Ubuntu 22.04 环境…"
                                } else {
                                    "正在准备 Telegram 下载后端与 WebUI…"
                                },
                                progress = overallPercent(completedWeight, done, totalWeight),
                            )
                        )
                    }.use { stream ->
                        TarExtractor.extractGzipTar(stream, staging.toPath(), isCancelled)
                    }
                }
                if (isCancelled()) throw CancellationException("初始化已取消")

                // Atomic swap: keep the previous directory until the new one is ready.
                deleteTree(backup)
                if (targetDir.exists() && !targetDir.renameTo(backup)) {
                    throw IOException("无法替换旧目录: ${targetDir.absolutePath}")
                }
                if (!staging.renameTo(targetDir)) {
                    restoreBackup(targetDir, backup)
                    throw IOException("无法启用新解压的目录: ${targetDir.absolutePath}")
                }
                writeMarker(marker, component.sha256)
                deleteTree(backup)
                completedWeight += component.compressedSize
                onProgress(
                    SetupProgress(
                        title = "正在完成初始化",
                        detail = "$label 已就绪",
                        progress = overallPercent(completedWeight, 0, totalWeight),
                    )
                )
            } catch (exc: Exception) {
                deleteTree(staging)
                throw exc
            }
        }
        onProgress(SetupProgress("初始化完成", "运行环境已就绪", 1000))
    }

    /** Removes extracted runtime files; user data is kept unless keepData is false. */
    fun reset(keepData: Boolean = true) {
        for (dir in listOf(dirs.rootfs, dirs.app, dirs.meta)) {
            deleteTree(dir)
        }
        cleanupStaleStaging(dirs, restore = false)
        if (!keepData) {
            deleteTree(dirs.data)
        }
    }

    private fun restoreBackup(target: File, backup: File) {
        if (backup.exists() && !target.exists()) {
            backup.renameTo(target)
        }
    }

    private fun isInstalled(
        component: AssetComponent,
        dir: File,
        marker: File,
        essentials: (File) -> Boolean,
    ): Boolean {
        if (!dir.isDirectory || !marker.isFile) return false
        val installedSha = try {
            marker.readText(Charsets.UTF_8).trim()
        } catch (_: IOException) {
            return false
        }
        if (installedSha != component.sha256) return false
        return try {
            essentials(dir)
        } catch (_: Exception) {
            false
        }
    }

    private fun checkFreeSpace(pending: List<Pair<String, AssetComponent>>) {
        // Old extracted dirs remain until the atomic swap, so peak usage is the
        // existing runtime plus the new staging directory.
        val existingBytes = treeSize(dirs.rootfs) + treeSize(dirs.app)
        val required = existingBytes + pending.sumOf { it.second.installedSize } + 32L * 1024 * 1024
        val stat = StatFs(dirs.root.absolutePath)
        val available = stat.availableBytes
        if (available < required) {
            val needMb = (required + 1024 * 1024 - 1) / (1024 * 1024)
            val freeMb = available / (1024 * 1024)
            throw IOException("存储空间不足：初始化需要约 ${needMb} MB，当前可用 ${freeMb} MB")
        }
    }

    private fun treeSize(dir: File): Long {
        if (!dir.exists()) return 0L
        var total = 0L
        try {
            Files.walkFileTree(dir.toPath(), object : SimpleFileVisitor<Path>() {
                override fun visitFile(path: Path, attrs: BasicFileAttributes): FileVisitResult {
                    if (attrs.isRegularFile) total += attrs.size()
                    return FileVisitResult.CONTINUE
                }

                override fun visitFileFailed(path: Path, exc: IOException): FileVisitResult {
                    return FileVisitResult.CONTINUE
                }
            })
        } catch (_: IOException) {
            // Ignore unreadable entries; the 32 MB margin covers small inaccuracies.
        }
        return total
    }

    private fun verifyAsset(
        component: AssetComponent,
        isCancelled: () -> Boolean,
        onProgress: (Float) -> Unit,
    ) {
        val digest = MessageDigest.getInstance("SHA-256")
        var processed = 0L
        val buffer = ByteArray(128 * 1024)
        var lastReport = 0L
        context.assets.open(component.assetName).use { input ->
            while (true) {
                if (isCancelled()) throw CancellationException("初始化已取消")
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
                processed += read
                if (processed - lastReport >= 512 * 1024 || processed >= component.compressedSize) {
                    lastReport = processed
                    val fraction = if (component.compressedSize > 0) {
                        (processed.toFloat() / component.compressedSize).coerceIn(0f, 1f)
                    } else {
                        1f
                    }
                    onProgress(fraction)
                }
            }
        }
        val actual = digest.digest().joinToString("") { "%02x".format(it) }
        if (!actual.equals(component.sha256, ignoreCase = true)) {
            throw IOException("内置资源校验失败（${component.assetName}），APK 可能已损坏，请重新安装。")
        }
        onProgress(1f)
    }

    private fun overallPercent(completedWeight: Long, currentOffset: Long, totalWeight: Long): Int {
        if (totalWeight <= 0) return 1000
        val total = completedWeight + currentOffset
        return ((total * 1000) / totalWeight).toInt().coerceIn(0, 1000)
    }

    private fun writeMarker(marker: File, sha256: String) {
        marker.parentFile?.mkdirs()
        val temp = File(marker.parentFile, marker.name + ".tmp")
        temp.writeText(sha256 + "\n", Charsets.UTF_8)
        if (!temp.renameTo(marker)) {
            marker.writeText(sha256 + "\n", Charsets.UTF_8)
            temp.delete()
        }
    }

    companion object {
        fun deleteTree(file: File) {
            if (!file.exists()) return
            try {
                val root = file.toPath()
                if (!Files.exists(root)) return
                Files.walkFileTree(root, object : SimpleFileVisitor<Path>() {
                    override fun visitFile(path: Path, attrs: BasicFileAttributes): FileVisitResult {
                        Files.deleteIfExists(path)
                        return FileVisitResult.CONTINUE
                    }

                    override fun postVisitDirectory(dir: Path, exc: IOException?): FileVisitResult {
                        Files.deleteIfExists(dir)
                        return FileVisitResult.CONTINUE
                    }
                })
            } catch (_: IOException) {
                // Fallback: best effort with File API.
                file.deleteRecursively()
            }
        }

        private fun cleanupStaleStaging(dirs: AppPaths, restore: Boolean) {
            if (restore) {
                // Recover an interrupted atomic swap before removing backups.
                for (key in listOf("rootfs", "payload")) {
                    val target = File(dirs.root, key)
                    val backup = File(dirs.root, "$key.old")
                    if (!target.exists() && backup.exists()) {
                        backup.renameTo(target)
                    }
                }
            }
            for (name in listOf("rootfs.staging", "payload.staging", "rootfs.old", "payload.old")) {
                deleteTree(File(dirs.root, name))
            }
        }
    }
}
