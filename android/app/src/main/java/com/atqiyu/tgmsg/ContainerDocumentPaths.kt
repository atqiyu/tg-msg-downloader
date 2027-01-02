package com.atqiyu.tgmsg

import java.io.File

/** Pure path/id mapping used by [ContainerDocumentsProvider] (unit-testable). */
object ContainerDocumentPaths {
    const val ROOT_ID = "root"
    private const val PREFIX = "$ROOT_ID/"

    fun documentIdFor(baseDir: File, file: File): String? {
        return try {
            val base = baseDir.canonicalFile
            val canonical = file.canonicalFile
            if (canonical == base) return ROOT_ID
            val basePath = base.path + File.separator
            if (!canonical.path.startsWith(basePath)) return null
            val relative = canonical.path.substring(basePath.length)
                .replace(File.separatorChar, '/')
            if (relative.isEmpty()) null else PREFIX + relative
        } catch (_: Exception) {
            null
        }
    }

    fun resolve(baseDir: File, documentId: String?): File? {
        if (documentId == null) return null
        if (documentId == ROOT_ID) return try {
            baseDir.canonicalFile
        } catch (_: Exception) {
            null
        }
        if (!documentId.startsWith(PREFIX)) return null
        val relative = documentId.substring(PREFIX.length)
        if (relative.isEmpty()) return null
        val segments = relative.split('/')
        if (segments.any {
                it.isEmpty() || it == "." || it == ".." ||
                    it.contains('\u0000') || it.contains('\\')
            }
        ) {
            return null
        }
        return try {
            val base = baseDir.canonicalFile
            val candidate = File(base, segments.joinToString(File.separator)).canonicalFile
            if (candidate == base || candidate.path.startsWith(base.path + File.separator)) {
                candidate
            } else {
                null
            }
        } catch (_: Exception) {
            null
        }
    }

    fun isValidDisplayName(name: String?): Boolean {
        val trimmed = name?.trim().orEmpty()
        if (trimmed.isEmpty() || trimmed == "." || trimmed == "..") return false
        if (trimmed.length > 255) return false
        if (trimmed.contains('/') || trimmed.contains('\\') || trimmed.contains('\u0000')) {
            return false
        }
        return true
    }
}
