package com.atqiyu.tgmsg

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.util.concurrent.Executors

/** Handles WebView download links by fetching them with the local token and exporting via MediaStore. */
object WebDownloader {
    private val executor = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "tgmsg-web-download").apply { isDaemon = true }
    }
    private val mainHandler = Handler(Looper.getMainLooper())

    fun download(
        context: Context,
        port: Int,
        token: String,
        url: String,
        contentDisposition: String?,
        mimeHint: String?,
        onFinished: (Result<SavedFile>) -> Unit,
    ) {
        executor.execute {
            val result = try {
                Result.success(
                    downloadBlocking(
                        context,
                        port,
                        token,
                        url,
                        contentDisposition,
                        mimeHint,
                        explicitSubFolder = null,
                        markExportedAfterSave = true,
                    ),
                )
            } catch (exc: Exception) {
                Result.failure(exc)
            }
            mainHandler.post { onFinished(result) }
        }
    }

    /** Blocking variant used by the service's automatic post-download export. */
    fun saveToMediaStore(
        context: Context,
        port: Int,
        token: String,
        url: String,
        contentDisposition: String? = null,
        mimeHint: String? = null,
        subFolder: String = "",
    ): SavedFile = downloadBlocking(
        context,
        port,
        token,
        url,
        contentDisposition,
        mimeHint,
        explicitSubFolder = subFolder,
        markExportedAfterSave = false,
    )

    private fun downloadBlocking(
        context: Context,
        port: Int,
        token: String,
        rawUrl: String,
        contentDisposition: String?,
        mimeHint: String?,
        explicitSubFolder: String?,
        markExportedAfterSave: Boolean,
    ): SavedFile {
        val urlText = if (rawUrl.startsWith("/")) "http://127.0.0.1:$port$rawUrl" else rawUrl
        val uri = try {
            URI(urlText)
        } catch (exc: Exception) {
            throw IOException("无效的下载地址", exc)
        }
        val host = uri.host?.lowercase()
        if (uri.scheme != "http" || (host != "127.0.0.1" && host != "localhost") || uri.port != port) {
            throw IOException("仅允许下载本地服务提供的文件")
        }
        val connection = URL(urlText).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 10_000
            connection.readTimeout = 60_000
            connection.instanceFollowRedirects = false
            connection.setRequestProperty("X-Tgmsg-Token", token)
            val code = connection.responseCode
            if (code != HttpURLConnection.HTTP_OK) {
                val detail = connection.errorStream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
                throw IOException("下载失败：HTTP $code${detail?.take(160)?.let { " · ${it.trim()}" } ?: ""}")
            }
            val headerDisposition = connection.getHeaderField("Content-Disposition") ?: contentDisposition
            val headerMime = connection.contentType?.substringBefore(';')?.trim().orEmpty()
            val filename = FileNames.parseContentDispositionFilename(headerDisposition)
                ?: FileNames.parseContentDispositionFilename(contentDisposition)
                ?: FileNames.filenameFromUrl(urlText)
                ?: "download"
            val safeName = FileNames.sanitizeDisplayName(filename)
            val mime = headerMime.ifEmpty {
                mimeHint?.substringBefore(';')?.trim().orEmpty().ifEmpty {
                    FileNames.mimeTypeForName(safeName)
                }
            }
            val kind = ExportKind.forMime(mime)
            val fileRef = ExportTarget.parseTaskFileUrl(urlText)
            val subFolder = explicitSubFolder
                ?: fileRef?.let { ExportTarget.resolveSubFolder(port, token, it) }
                ?: ""
            val saved = connection.inputStream.use { input ->
                MediaStoreExporter.saveStream(context, safeName, mime, kind, input, subFolder)
            }
            if (markExportedAfterSave && fileRef != null && fileRef.artifactPath.startsWith("media/")) {
                val marked = ExportTarget.markExported(
                    port,
                    token,
                    fileRef.taskId,
                    fileRef.artifactPath,
                    saved.location,
                )
                if (!marked) {
                    AppLogger.w("WebDownloader", "标记导出失败 ${fileRef.artifactPath}")
                }
            }
            return saved
        } finally {
            connection.disconnect()
        }
    }
}
