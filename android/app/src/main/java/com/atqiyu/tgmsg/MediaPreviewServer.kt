package com.atqiyu.tgmsg

import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Base64
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileInputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.net.URLEncoder
import java.security.SecureRandom
import java.util.concurrent.Executors

/**
 * Tiny loopback HTTP server that streams MediaStore-exported media back to the
 * WebUI for in-app preview after the private copy has been deleted.
 *
 * Security: bound to 127.0.0.1 only, every URL carries a per-process random
 * token, and only files under Movies/Pictures/Download/tgmsgdown are resolved.
 */
object MediaPreviewServer {
    private const val MAX_REQUEST_BYTES = 8192
    private const val BUFFER_SIZE = 64 * 1024

    @Volatile
    private var serverSocket: ServerSocket? = null

    @Volatile
    private var port: Int = 0

    private val token: String by lazy {
        val bytes = ByteArray(24)
        SecureRandom().nextBytes(bytes)
        Base64.encodeToString(
            bytes,
            Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING,
        )
    }

    private val clientExecutor = Executors.newFixedThreadPool(4) { runnable ->
        Thread(runnable, "tgmsg-media-preview").apply { isDaemon = true }
    }
    private val acceptExecutor = Executors.newSingleThreadExecutor { runnable ->
        Thread(runnable, "tgmsg-media-accept").apply { isDaemon = true }
    }

    fun urlFor(context: Context, location: String?): String? {
        val parsed = MediaPreviewSupport.normalizeExportLocation(location) ?: return null
        if (!ensureStarted(context.applicationContext)) return null
        val currentPort = port
        if (currentPort <= 0) return null
        val encoded = URLEncoder.encode(parsed.path, "UTF-8")
        return "http://127.0.0.1:$currentPort/media/$token?path=$encoded"
    }

    /** Opens an exported media file with a system viewer (fallback action). */
    fun openExternally(context: Context, location: String?): Boolean {
        val appContext = context.applicationContext
        val parsed = MediaPreviewSupport.normalizeExportLocation(location) ?: return false
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return false
        val media = resolveMediaStore(appContext, parsed) ?: return false
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(media.uri, media.mime)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        Handler(Looper.getMainLooper()).post {
            try {
                appContext.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            } catch (exc: Exception) {
                AppLogger.w("MediaPreviewServer", "打开已导出媒体失败", exc)
            }
        }
        return true
    }

    /** Deletes one exported media file from MediaStore (or legacy storage). */
    fun deleteExported(context: Context, location: String?): Boolean {
        val appContext = context.applicationContext
        val parsed = MediaPreviewSupport.normalizeExportLocation(location) ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val source = try {
                resolveMediaStore(appContext, parsed)
            } catch (exc: Exception) {
                AppLogger.w("MediaPreviewServer", "查询待删除媒体失败", exc)
                return false
            } ?: return true // already removed
            val deleted = try {
                appContext.contentResolver.delete(source.uri, null, null) > 0
            } catch (exc: Exception) {
                AppLogger.w("MediaPreviewServer", "删除已导出媒体失败", exc)
                false
            }
            if (deleted) cleanupEmptyExportDirs(parsed.relativePath)
            return deleted
        } else {
            val source = resolveLegacyFile(parsed) ?: return true
            val file = source.file ?: return true
            val deleted = try {
                !file.exists() || file.delete()
            } catch (exc: Exception) {
                AppLogger.w("MediaPreviewServer", "删除已导出媒体文件失败", exc)
                false
            }
            if (deleted) cleanupEmptyExportDirs(parsed.relativePath)
            return deleted
        }
    }

    /** Best-effort removal of now-empty tgmsgdown/<chat>/<message>/ folders. */
    @Suppress("DEPRECATION")
    private fun cleanupEmptyExportDirs(relativePath: String) {
        try {
            val root = Environment.getExternalStorageDirectory() ?: return
            var dir: File? = File(root, relativePath.trimEnd('/'))
            var guard = 0
            while (dir != null && dir.name != "tgmsgdown" && guard < 8) {
                guard++
                if (!dir.isDirectory) break
                val children = dir.list()
                if (children == null || children.isNotEmpty()) break
                if (!dir.delete()) break
                dir = dir.parentFile
            }
        } catch (_: Exception) {
            // Scoped storage may allow MediaStore deletes but reject rmdir; non-fatal.
        }
    }

    private fun ensureStarted(context: Context): Boolean {
        appContext = context.applicationContext
        if (serverSocket?.isClosed == false) return true
        synchronized(this) {
            if (serverSocket?.isClosed == false) return true
            return try {
                val socket = ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"))
                serverSocket = socket
                port = socket.localPort
                acceptExecutor.execute { acceptLoop(context, socket) }
                true
            } catch (exc: Exception) {
                AppLogger.w("MediaPreviewServer", "启动本地媒体预览服务失败", exc)
                false
            }
        }
    }

    private fun acceptLoop(context: Context, server: ServerSocket) {
        while (!server.isClosed) {
            val client = try {
                server.accept()
            } catch (_: IOException) {
                if (server.isClosed) break
                continue
            }
            try {
                clientExecutor.execute { handleClient(context, client) }
            } catch (_: Exception) {
                closeQuietly(client)
            }
        }
    }

    private data class MediaSource(
        val uri: Uri,
        val file: File?,
        val mime: String,
        val size: Long,
    )

    private fun handleClient(context: Context, socket: Socket) {
        try {
            socket.soTimeout = 15000
            val input = BufferedInputStream(socket.getInputStream())
            val requestLine = readLine(input) ?: return
            var headerBytes = requestLine.length
            val headers = HashMap<String, String>()
            while (true) {
                val line = readLine(input) ?: break
                if (line.isEmpty()) break
                headerBytes += line.length
                if (headerBytes > MAX_REQUEST_BYTES) return
                val colon = line.indexOf(':')
                if (colon > 0) {
                    headers[line.substring(0, colon).trim().lowercase()] =
                        line.substring(colon + 1).trim()
                }
            }
            val parts = requestLine.split(' ')
            if (parts.size < 2) {
                respondText(socket, "400 Bad Request", "Bad Request")
                return
            }
            val method = parts[0].uppercase()
            val target = parts[1]
            if (method != "GET" && method != "HEAD") {
                respondText(socket, "405 Method Not Allowed", "Method Not Allowed")
                return
            }
            val pathPart = target.substringBefore('?')
            if (pathPart != "/media/$token") {
                respondText(socket, "404 Not Found", "Not Found")
                return
            }
            val query = target.substringAfter('?', "")
            val requestedPath = query
                .split('&')
                .firstOrNull { it.startsWith("path=") }
                ?.substringAfter('=')
                ?.let { URLDecoder.decode(it, "UTF-8") }
            val location = MediaPreviewSupport.normalizeExportLocation(requestedPath)
            if (location == null) {
                respondText(socket, "404 Not Found", "Not Found")
                return
            }
            val source = resolve(context, location)
            if (source == null) {
                respondText(socket, "404 Not Found", "Not Found")
                return
            }
            serve(socket, source, headers["range"], headOnly = method == "HEAD")
        } catch (exc: Exception) {
            AppLogger.w("MediaPreviewServer", "处理媒体预览请求失败", exc)
        } finally {
            closeQuietly(socket)
        }
    }

    private fun resolve(context: Context, location: ExportLocation): MediaSource? {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            resolveMediaStore(context, location)
        } else {
            resolveLegacyFile(location)
        }
    }

    private fun resolveMediaStore(context: Context, location: ExportLocation): MediaSource? {
        val collection = when (location.kind) {
            "video" -> MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            "image" -> MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            else -> MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        }
        val projection = arrayOf(
            MediaStore.MediaColumns._ID,
            MediaStore.MediaColumns.SIZE,
            MediaStore.MediaColumns.MIME_TYPE,
        )
        return try {
            context.contentResolver.query(
                collection,
                projection,
                "${MediaStore.MediaColumns.RELATIVE_PATH}=? AND ${MediaStore.MediaColumns.DISPLAY_NAME}=?",
                arrayOf(location.relativePath, location.displayName),
                null,
            )?.use { cursor ->
                if (!cursor.moveToFirst()) return null
                val id = cursor.getLong(0)
                val size = if (cursor.isNull(1)) 0L else cursor.getLong(1)
                val mime = cursor.getString(2)?.takeIf { it.isNotBlank() } ?: location.mime
                MediaSource(ContentUris.withAppendedId(collection, id), null, mime, size)
            }
        } catch (exc: Exception) {
            AppLogger.w("MediaPreviewServer", "查询媒体库失败 ${location.path}", exc)
            null
        }
    }

    @Suppress("DEPRECATION")
    private fun resolveLegacyFile(location: ExportLocation): MediaSource? {
        val root = Environment.getExternalStorageDirectory() ?: return null
        val file = File(root, location.path)
        if (!file.isFile) return null
        return MediaSource(Uri.fromFile(file), file, location.mime, file.length())
    }

    private fun serve(
        socket: Socket,
        source: MediaSource,
        rangeHeader: String?,
        headOnly: Boolean,
    ) {
        val output = socket.getOutputStream()
        var descriptor: android.os.ParcelFileDescriptor? = null
        var stream: FileInputStream? = null
        try {
            val fileStream: FileInputStream
            var total = source.size
            if (source.file != null) {
                fileStream = FileInputStream(source.file)
            } else {
                val pfd = socketContext().contentResolver.openFileDescriptor(source.uri, "r")
                    ?: throw IOException("无法打开媒体文件")
                descriptor = pfd
                if (total <= 0) {
                    val stat = try {
                        pfd.statSize
                    } catch (_: Exception) {
                        -1L
                    }
                    if (stat > 0) total = stat
                }
                fileStream = FileInputStream(pfd.fileDescriptor)
            }
            stream = fileStream
            if (total <= 0) {
                total = fileStream.channel.size()
            }
            val range = MediaPreviewSupport.parseRange(rangeHeader, total)
            if (range is MediaPreviewSupport.RangeResult.Unsatisfiable) {
                writeHeaders(
                    output,
                    "416 Range Not Satisfiable",
                    listOf(
                        "Content-Range" to "bytes */$total",
                        "Content-Length" to "0",
                    ),
                )
                return
            }
            val start: Long
            val end: Long
            val status: String
            when (range) {
                is MediaPreviewSupport.RangeResult.Partial -> {
                    start = range.start
                    end = range.end
                    status = "206 Partial Content"
                }
                else -> {
                    start = 0
                    end = total - 1
                    status = "200 OK"
                }
            }
            val length = (end - start + 1).coerceAtLeast(0)
            val headers = ArrayList<Pair<String, String>>()
            headers.add("Content-Type" to source.mime)
            headers.add("Accept-Ranges" to "bytes")
            headers.add("Cache-Control" to "private, max-age=300")
            if (total > 0) {
                headers.add("Content-Length" to length.toString())
                if (status.startsWith("206")) {
                    headers.add("Content-Range" to "bytes $start-$end/$total")
                }
            }
            writeHeaders(output, status, headers)
            if (headOnly) return
            if (start > 0) fileStream.channel.position(start)
            var remaining = length
            val buffer = ByteArray(BUFFER_SIZE)
            while (remaining > 0) {
                val toRead = minOf(buffer.size.toLong(), remaining).toInt()
                val read = fileStream.read(buffer, 0, toRead)
                if (read < 0) break
                output.write(buffer, 0, read)
                remaining -= read
            }
            output.flush()
        } finally {
            try {
                stream?.close()
            } catch (_: Exception) {
            }
            try {
                descriptor?.close()
            } catch (_: Exception) {
            }
        }
    }

    // Resolver context is stored here when starting the server; requests use it
    // to access MediaStore without holding a static Context in callers.
    @Volatile
    private var appContext: Context? = null

    private fun socketContext(): Context =
        appContext ?: throw IOException("预览服务尚未初始化")

    private fun writeHeaders(
        output: OutputStream,
        status: String,
        headers: List<Pair<String, String>>,
    ) {
        val builder = StringBuilder("HTTP/1.1 ").append(status).append("\r\n")
        for ((name, value) in headers) {
            builder.append(name).append(": ").append(value).append("\r\n")
        }
        builder.append("Connection: close\r\n\r\n")
        output.write(builder.toString().toByteArray(Charsets.UTF_8))
    }

    private fun respondText(socket: Socket, status: String, message: String) {
        try {
            val output = socket.getOutputStream()
            val bytes = message.toByteArray(Charsets.UTF_8)
            writeHeaders(
                output,
                status,
                listOf(
                    "Content-Type" to "text/plain; charset=utf-8",
                    "Content-Length" to bytes.size.toString(),
                ),
            )
            output.write(bytes)
            output.flush()
        } catch (_: Exception) {
        }
    }

    private fun readLine(input: InputStream): String? {
        val out = ByteArrayOutputStream()
        var previous = -1
        while (true) {
            val b = input.read()
            if (b == -1) {
                return if (out.size() == 0) null
                else out.toString(Charsets.UTF_8.name())
            }
            if (b == '\n'.code) {
                val bytes = out.toByteArray()
                val length = if (previous == '\r'.code && bytes.isNotEmpty()) bytes.size - 1 else bytes.size
                return String(bytes, 0, length, Charsets.UTF_8)
            }
            out.write(b)
            previous = b
            if (out.size() > MAX_REQUEST_BYTES) return null
        }
    }

    private fun closeQuietly(socket: Socket) {
        try {
            socket.close()
        } catch (_: Exception) {
        }
    }
}
