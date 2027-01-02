package com.atqiyu.tgmsg

data class ExportLocation(
    val kind: String,
    val relativePath: String,
    val displayName: String,
    val mime: String,
) {
    val path: String
        get() = relativePath + displayName
}

/** Pure helpers for the loopback MediaStore preview server. */
object MediaPreviewSupport {
    fun normalizeExportLocation(raw: String?): ExportLocation? {
        val normalized = raw?.trim()?.replace('\\', '/')?.trimStart('/') ?: return null
        if (normalized.isEmpty()) return null
        val segments = normalized.split('/')
        if (segments.size < 2) return null
        if (segments.any { it.isEmpty() || it == "." || it == ".." || it.contains('\u0000') }) {
            return null
        }
        val kind = when (segments.first()) {
            "Movies" -> "video"
            "Pictures" -> "image"
            "Download" -> "download"
            else -> return null
        }
        val name = segments.last()
        val relative = segments.dropLast(1).joinToString("/") + "/"
        return ExportLocation(
            kind = kind,
            relativePath = relative,
            displayName = name,
            mime = FileNames.mimeTypeForName(name),
        )
    }

    sealed class RangeResult {
        data object None : RangeResult()
        data class Partial(val start: Long, val end: Long) : RangeResult()
        data object Unsatisfiable : RangeResult()
    }

    fun parseRange(header: String?, total: Long): RangeResult {
        if (header.isNullOrBlank()) return RangeResult.None
        if (!header.startsWith("bytes=", ignoreCase = true)) return RangeResult.None
        val spec = header.substring(6).trim()
        if (spec.isEmpty() || spec.contains(',')) return RangeResult.None
        val dash = spec.indexOf('-')
        if (dash < 0 || total <= 0) return RangeResult.Unsatisfiable
        val startText = spec.substring(0, dash).trim()
        val endText = spec.substring(dash + 1).trim()
        return try {
            val start: Long
            val end: Long
            if (startText.isEmpty()) {
                if (endText.isEmpty()) return RangeResult.Unsatisfiable
                val suffix = endText.toLong()
                if (suffix <= 0) return RangeResult.Unsatisfiable
                start = (total - suffix).coerceAtLeast(0)
                end = total - 1
            } else {
                start = startText.toLong()
                if (start < 0 || start >= total) return RangeResult.Unsatisfiable
                val requestedEnd = if (endText.isEmpty() || endText == "*") {
                    total - 1
                } else {
                    endText.toLong()
                }
                if (requestedEnd < start) return RangeResult.Unsatisfiable
                end = requestedEnd.coerceAtMost(total - 1)
            }
            if (end < start) RangeResult.Unsatisfiable else RangeResult.Partial(start, end)
        } catch (_: NumberFormatException) {
            RangeResult.Unsatisfiable
        }
    }
}
