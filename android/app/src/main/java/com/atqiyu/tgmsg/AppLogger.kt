package com.atqiyu.tgmsg

import android.content.Context
import android.util.Log
import java.io.File
import java.io.IOException
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter

/** Tiny rotating file logger shared by the Android shell. */
object AppLogger {
    private const val MAX_BYTES = 1_500_000L
    private const val MAX_LINES_TAIL = 120
    private val timestampFormat = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss.SSS")

    @Volatile
    private var logFile: File? = null

    fun init(context: Context) {
        val dir = File(context.filesDir, "logs")
        dir.mkdirs()
        logFile = File(dir, "app.log")
    }

    fun i(tag: String, message: String) {
        write("I", tag, message, null)
        Log.i("Tgmsg/$tag", message)
    }

    fun w(tag: String, message: String, throwable: Throwable? = null) {
        write("W", tag, message, throwable)
        Log.w("Tgmsg/$tag", message, throwable)
    }

    fun e(tag: String, message: String, throwable: Throwable? = null) {
        write("E", tag, message, throwable)
        Log.e("Tgmsg/$tag", message, throwable)
    }

    private fun write(level: String, tag: String, message: String, throwable: Throwable?) {
        val file = logFile ?: return
        val line = buildString {
            append(OffsetDateTime.now().format(timestampFormat))
            append(' ').append(level).append('/').append(tag).append(": ")
            append(message)
            if (throwable != null) {
                append(" | ").append(throwable.javaClass.simpleName).append(": ")
                append(throwable.message ?: "")
                val first = throwable.stackTrace.firstOrNull()
                if (first != null) append(" @ ").append(first)
                var cause = throwable.cause
                var depth = 0
                while (cause != null && depth < 3) {
                    append(" <- ").append(cause.javaClass.simpleName).append(": ")
                    append(cause.message ?: "")
                    cause = cause.cause
                    depth++
                }
            }
            append('\n')
        }
        synchronized(this) {
            try {
                if (file.length() > MAX_BYTES) {
                    val backup = File(file.parentFile, file.name + ".1")
                    backup.delete()
                    file.renameTo(backup)
                }
                file.appendText(line, Charsets.UTF_8)
            } catch (_: IOException) {
                // Logging must never crash the app.
            }
        }
    }

    fun readTail(file: File, maxLines: Int = MAX_LINES_TAIL): String {
        if (!file.isFile) return ""
        return try {
            val bytes = file.readBytes()
            val text = bytes.toString(Charsets.UTF_8)
            val lines = text.split('\n')
            lines.takeLast(maxLines).joinToString("\n").trimEnd()
        } catch (_: IOException) {
            ""
        }
    }

    fun readAll(): String {
        val file = logFile ?: return ""
        return try {
            if (file.isFile) file.readText(Charsets.UTF_8) else ""
        } catch (_: IOException) {
            ""
        }
    }
}
