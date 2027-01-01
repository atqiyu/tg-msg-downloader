package com.atqiyu.tgmsg

import java.io.ByteArrayOutputStream
import java.net.URI

/** Pure helpers shared by WebView downloads and MediaStore exports. */
object FileNames {
    private val invalidChars = Regex("[\\\\/:*?\"<>|\\x00-\\x1F]")

    fun parseContentDispositionFilename(header: String?): String? {
        if (header.isNullOrBlank()) return null
        val parts = splitHeaderParameters(header)
        val extended = parts.firstOrNull { it.first.equals("filename*", ignoreCase = true) }?.second
        if (extended != null) {
            val decoded = decodeExtendedValue(extended)
            if (!decoded.isNullOrBlank()) return decoded
        }
        val plain = parts.firstOrNull { it.first.equals("filename", ignoreCase = true) }?.second
        if (plain != null) {
            val unquoted = unquote(plain)
            if (unquoted.isNotBlank()) return unquoted
        }
        return null
    }

    fun filenameFromUrl(url: String?): String? {
        if (url.isNullOrBlank()) return null
        return try {
            val uri = URI(url)
            val path = uri.rawPath ?: return null
            val last = path.trimEnd('/').substringAfterLast('/')
            if (last.isBlank()) null else percentDecode(last, Charsets.UTF_8)
        } catch (_: Exception) {
            val stripped = url.substringBefore('#').substringBefore('?').trimEnd('/')
            val last = stripped.substringAfterLast('/')
            if (last.isBlank()) null else percentDecode(last, Charsets.UTF_8)
        }
    }

    fun sanitizeDisplayName(name: String?, fallback: String = "download"): String {
        val source = (name ?: "").trim()
        var cleaned = source.replace(invalidChars, "_").trim().trimEnd('.', ' ')
        if (cleaned.isEmpty() || cleaned == "." || cleaned == "..") cleaned = fallback
        val maxLength = 180
        if (cleaned.length > maxLength) {
            val dot = cleaned.lastIndexOf('.')
            val extension = if (dot > 0 && cleaned.length - dot <= 12) cleaned.substring(dot) else ""
            val base = cleaned.substring(0, maxLength - extension.length)
            cleaned = base + extension
        }
        return cleaned
    }

    fun sanitizeFolderName(name: String?, fallback: String = "chat", maxLength: Int = 80): String {
        var cleaned = sanitizeDisplayName(name, fallback).trimStart('.', ' ').trim()
        if (cleaned.isEmpty() || cleaned == "." || cleaned == "..") cleaned = fallback
        if (cleaned.length > maxLength) {
            cleaned = cleaned.substring(0, maxLength).trim().trimEnd('.', ' ')
            if (cleaned.isEmpty()) cleaned = fallback
        }
        return cleaned
    }

    fun mimeTypeForName(name: String): String {
        val extension = name.substringAfterLast('.', "").lowercase()
        return when (extension) {
            "jpg", "jpeg" -> "image/jpeg"
            "png" -> "image/png"
            "gif" -> "image/gif"
            "webp" -> "image/webp"
            "bmp" -> "image/bmp"
            "avif" -> "image/avif"
            "heic" -> "image/heic"
            "mp4" -> "video/mp4"
            "mkv" -> "video/x-matroska"
            "webm" -> "video/webm"
            "mov" -> "video/quicktime"
            "3gp" -> "video/3gpp"
            "avi" -> "video/x-msvideo"
            "mp3" -> "audio/mpeg"
            "m4a" -> "audio/mp4"
            "flac" -> "audio/flac"
            "ogg", "oga" -> "audio/ogg"
            "opus" -> "audio/opus"
            "wav" -> "audio/wav"
            "aac" -> "audio/aac"
            "json" -> "application/json"
            "txt", "md", "log" -> "text/plain"
            "pdf" -> "application/pdf"
            "zip" -> "application/zip"
            "apk" -> "application/vnd.android.package-archive"
            "vcf" -> "text/vcard"
            "xml" -> "application/xml"
            else -> "application/octet-stream"
        }
    }

    private fun splitHeaderParameters(header: String): List<Pair<String, String>> {
        val parts = ArrayList<Pair<String, String>>()
        var index = 0
        val length = header.length
        while (index < length) {
            var segmentEnd = index
            var inQuotes = false
            while (segmentEnd < length) {
                val ch = header[segmentEnd]
                if (ch == '"' && (segmentEnd == 0 || header[segmentEnd - 1] != '\\')) {
                    inQuotes = !inQuotes
                }
                if (ch == ';' && !inQuotes) break
                segmentEnd++
            }
            val segment = header.substring(index, segmentEnd).trim()
            val equals = segment.indexOf('=')
            if (equals > 0) {
                parts.add(segment.substring(0, equals).trim() to segment.substring(equals + 1).trim())
            }
            index = segmentEnd + 1
        }
        return parts
    }

    private fun unquote(value: String): String {
        val trimmed = value.trim()
        if (trimmed.length >= 2 && trimmed.startsWith("\"") && trimmed.endsWith("\"")) {
            val inner = trimmed.substring(1, trimmed.length - 1)
            val out = StringBuilder(inner.length)
            var escaped = false
            for (ch in inner) {
                if (escaped) {
                    out.append(ch)
                    escaped = false
                } else if (ch == '\\') {
                    escaped = true
                } else {
                    out.append(ch)
                }
            }
            return out.toString()
        }
        return trimmed
    }

    private fun decodeExtendedValue(value: String): String? {
        val raw = unquote(value)
        val firstQuote = raw.indexOf('\'')
        val secondQuote = if (firstQuote >= 0) raw.indexOf('\'', firstQuote + 1) else -1
        if (firstQuote < 0 || secondQuote < 0) return null
        val charsetName = raw.substring(0, firstQuote).trim().ifEmpty { "UTF-8" }
        val encoded = raw.substring(secondQuote + 1)
        val charset = try {
            Charsets.UTF_8.let { if (charsetName.equals("utf-8", true)) it else java.nio.charset.Charset.forName(charsetName) }
        } catch (_: Exception) {
            Charsets.UTF_8
        }
        return percentDecode(encoded, charset)
    }

    private fun percentDecode(value: String, charset: java.nio.charset.Charset): String {
        val out = ByteArrayOutputStream(value.length)
        var index = 0
        while (index < value.length) {
            val ch = value[index]
            if (ch == '%' && index + 2 < value.length) {
                val hi = Character.digit(value[index + 1], 16)
                val lo = Character.digit(value[index + 2], 16)
                if (hi >= 0 && lo >= 0) {
                    out.write((hi shl 4) or lo)
                    index += 3
                    continue
                }
            }
            out.write(ch.toString().toByteArray(charset))
            index++
        }
        return out.toString(charset.name())
    }
}
