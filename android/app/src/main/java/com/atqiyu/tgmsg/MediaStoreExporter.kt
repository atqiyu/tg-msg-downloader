package com.atqiyu.tgmsg

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream

enum class ExportKind(val relativeDir: String) {
    VIDEO("Movies/tgmsgdown"),
    IMAGE("Pictures/tgmsgdown"),
    AUDIO("Music/tgmsgdown"),
    DOWNLOAD("Download/tgmsgdown");

    companion object {
        fun forMime(mime: String): ExportKind {
            val normalized = mime.lowercase()
            return when {
                normalized.startsWith("video/") -> VIDEO
                normalized.startsWith("image/") -> IMAGE
                normalized.startsWith("audio/") -> AUDIO
                else -> DOWNLOAD
            }
        }
    }
}

data class SavedFile(
    val uri: Uri?,
    val displayName: String,
    val location: String,
)

/** Saves streams into public MediaStore collections without broad storage permissions. */
object MediaStoreExporter {
    private const val BUFFER_SIZE = 1024 * 1024

    fun saveStream(
        context: Context,
        displayName: String,
        mimeType: String,
        kind: ExportKind,
        input: InputStream,
    ): SavedFile {
        val safeName = FileNames.sanitizeDisplayName(displayName)
        val normalizedMime = mimeType.substringBefore(';').trim().ifEmpty {
            FileNames.mimeTypeForName(safeName)
        }
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            saveScoped(context, safeName, normalizedMime, kind, input)
        } else {
            saveLegacy(context, safeName, normalizedMime, kind, input)
        }
    }

    fun saveText(context: Context, displayName: String, content: String): SavedFile {
        val bytes = content.toByteArray(Charsets.UTF_8)
        return saveStream(
            context,
            displayName,
            "text/plain",
            ExportKind.DOWNLOAD,
            bytes.inputStream(),
        )
    }

    private fun saveScoped(
        context: Context,
        displayName: String,
        mimeType: String,
        kind: ExportKind,
        input: InputStream,
    ): SavedFile {
        val resolver = context.contentResolver
        val collection = when (kind) {
            ExportKind.VIDEO -> MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            ExportKind.IMAGE -> MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            ExportKind.AUDIO -> MediaStore.Audio.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
            ExportKind.DOWNLOAD -> MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        }
        val relativePath = kind.relativeDir.trimEnd('/') + "/"
        val uniqueName = uniqueDisplayName(resolver, collection, relativePath, displayName)
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, uniqueName)
            put(MediaStore.MediaColumns.MIME_TYPE, mimeType)
            put(MediaStore.MediaColumns.RELATIVE_PATH, relativePath)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = resolver.insert(collection, values)
            ?: throw IOException("无法在系统媒体库中创建文件: $uniqueName")
        try {
            resolver.openOutputStream(uri, "w").use { output ->
                if (output == null) throw IOException("无法打开系统媒体库输出流")
                copyStream(input, output)
            }
            val done = ContentValues().apply {
                put(MediaStore.MediaColumns.IS_PENDING, 0)
            }
            resolver.update(uri, done, null, null)
        } catch (exc: Exception) {
            try {
                resolver.delete(uri, null, null)
            } catch (_: Exception) {
                // Best effort rollback.
            }
            throw exc
        }
        return SavedFile(uri, uniqueName, "$relativePath$uniqueName")
    }

    private fun uniqueDisplayName(
        resolver: android.content.ContentResolver,
        collection: Uri,
        relativePath: String,
        displayName: String,
    ): String {
        val dot = displayName.lastIndexOf('.')
        val base = if (dot > 0) displayName.substring(0, dot) else displayName
        val extension = if (dot > 0) displayName.substring(dot) else ""
        var candidate = displayName
        for (index in 0 until 100) {
            if (index > 0) candidate = "$base ($index)$extension"
            val exists = try {
                resolver.query(
                    collection,
                    arrayOf(MediaStore.MediaColumns._ID),
                    "${MediaStore.MediaColumns.RELATIVE_PATH}=? AND ${MediaStore.MediaColumns.DISPLAY_NAME}=?",
                    arrayOf(relativePath, candidate),
                    null,
                )?.use { cursor -> cursor.moveToFirst() } ?: false
            } catch (_: Exception) {
                false
            }
            if (!exists) return candidate
        }
        return "$base-${System.currentTimeMillis()}$extension"
    }

    @Suppress("DEPRECATION")
    private fun saveLegacy(
        context: Context,
        displayName: String,
        mimeType: String,
        kind: ExportKind,
        input: InputStream,
    ): SavedFile {
        val baseDir = when (kind) {
            ExportKind.VIDEO -> Environment.DIRECTORY_MOVIES
            ExportKind.IMAGE -> Environment.DIRECTORY_PICTURES
            ExportKind.AUDIO -> Environment.DIRECTORY_MUSIC
            ExportKind.DOWNLOAD -> Environment.DIRECTORY_DOWNLOADS
        }
        val directory = File(
            Environment.getExternalStoragePublicDirectory(baseDir),
            kind.relativeDir.substringAfter('/'),
        )
        if (!directory.exists() && !directory.mkdirs()) {
            throw IOException("无法创建目录: ${directory.absolutePath}")
        }
        val dot = displayName.lastIndexOf('.')
        val base = if (dot > 0) displayName.substring(0, dot) else displayName
        val extension = if (dot > 0) displayName.substring(dot) else ""
        var file = File(directory, displayName)
        var index = 0
        while (file.exists() && index < 100) {
            index++
            file = File(directory, "$base ($index)$extension")
        }
        try {
            FileOutputStream(file).use { output -> copyStream(input, output) }
        } catch (exc: SecurityException) {
            throw IOException("没有写入公共下载目录的权限，请在系统设置中允许存储权限", exc)
        }
        MediaScannerConnection.scanFile(context, arrayOf(file.absolutePath), arrayOf(mimeType), null)
        return SavedFile(
            Uri.fromFile(file),
            file.name,
            "${kind.relativeDir}/${file.name}",
        )
    }

    private fun copyStream(input: InputStream, output: java.io.OutputStream) {
        val buffer = ByteArray(BUFFER_SIZE)
        while (true) {
            val read = input.read(buffer)
            if (read < 0) break
            output.write(buffer, 0, read)
        }
        output.flush()
    }
}
