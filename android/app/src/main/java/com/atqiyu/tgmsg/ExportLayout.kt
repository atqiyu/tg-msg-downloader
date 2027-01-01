package com.atqiyu.tgmsg

/**
 * Public storage folder layout:
 * <base>/tgmsgdown/<chat_title>/<message_id>/<file>
 * where base is Movies, Pictures or Download depending on the MIME type.
 */
object ExportLayout {
    fun subFolder(chatTitle: String?, messageId: String?): String {
        val chat = FileNames.sanitizeFolderName(chatTitle, fallback = "chat")
        val id = messageId?.trim()?.takeIf { value -> value.isNotEmpty() && value.all { it.isDigit() } }
        return if (id != null) "$chat/$id" else chat
    }

    fun messageIdForArtifact(path: String?, targetMessageId: String?): String {
        val normalized = path?.replace('\\', '/')?.trim().orEmpty()
        val parts = normalized.split('/')
        if (parts.size >= 3 && parts[0] == "media") {
            val candidate = parts[1]
            if (candidate.isNotEmpty() && candidate.all { it.isDigit() }) return candidate
        }
        return targetMessageId?.trim().orEmpty()
    }

    fun subFolderForArtifact(chatTitle: String?, targetMessageId: String?, path: String?): String =
        subFolder(chatTitle, messageIdForArtifact(path, targetMessageId))

    /** Normalizes a relative sub-folder for MediaStore, dropping unsafe segments. */
    fun normalizeSubFolder(subFolder: String?): String {
        if (subFolder.isNullOrBlank()) return ""
        val segments = ArrayList<String>()
        for (raw in subFolder.replace('\\', '/').split('/')) {
            val clean = FileNames.sanitizeFolderName(raw, fallback = "")
            if (clean.isEmpty() || clean == "." || clean == "..") continue
            segments.add(clean)
        }
        return segments.joinToString("/")
    }
}
