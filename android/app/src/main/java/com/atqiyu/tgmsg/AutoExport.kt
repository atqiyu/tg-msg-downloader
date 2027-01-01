package com.atqiyu.tgmsg

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.StandardCopyOption

/** One artifact of a completed task that should be exported to public storage. */
data class AutoExportArtifact(
    val key: String,
    val taskId: String,
    val path: String,
    val name: String,
    val mime: String,
    val kind: String,
    val chatTitle: String,
    val targetMessageId: String,
    val url: String,
) {
    val subFolder: String
        get() = ExportLayout.subFolderForArtifact(chatTitle, targetMessageId, path)
}

object AutoExportPlanner {
    /** Parses completed task artifacts from the /api/tasks JSON payload. */
    fun parseCompletedArtifacts(body: String): List<AutoExportArtifact> {
        val root = JSONObject(body)
        val tasks = root.optJSONArray("tasks") ?: return emptyList()
        val result = LinkedHashMap<String, AutoExportArtifact>()
        for (index in 0 until tasks.length()) {
            val task = tasks.optJSONObject(index) ?: continue
            if (task.optString("status") != "completed") continue
            val taskId = task.optString("id").trim()
            if (taskId.isEmpty()) continue
            val taskResult = task.optJSONObject("result") ?: continue
            val artifacts = taskResult.optJSONArray("artifacts") ?: continue
            val chatTitle = taskResult.optString("chat_title").trim()
            val targetMessageId = scalarString(taskResult.opt("message_id")).orEmpty()
            for (item in 0 until artifacts.length()) {
                val artifact = artifacts.optJSONObject(item) ?: continue
                val path = artifact.optString("path").trim()
                val url = artifact.optString("url").trim()
                if (path.isEmpty() || url.isEmpty()) continue
                val key = "$taskId:$path"
                if (key in result) continue
                val kind = artifact.optString("kind").trim().ifEmpty {
                    if (path.startsWith("media/")) "media" else "metadata"
                }
                result[key] = AutoExportArtifact(
                    key = key,
                    taskId = taskId,
                    path = path,
                    name = artifact.optString("name").trim().ifEmpty { path.substringAfterLast('/') },
                    mime = artifact.optString("mime").trim(),
                    kind = kind,
                    chatTitle = chatTitle,
                    targetMessageId = targetMessageId,
                    url = url,
                )
            }
        }
        return result.values.toList()
    }

    private fun scalarString(value: Any?): String? = when (value) {
        null, JSONObject.NULL -> null
        is Number -> value.toLong().toString()
        is String -> value.trim().ifEmpty { null }
        else -> null
    }
}

/**
 * Persistent record of completed-task files already exported to MediaStore.
 *
 * On the first run the existing completed tasks are only recorded as a
 * baseline, so upgrading does not mass-export old downloads. Files from tasks
 * that complete afterwards are exported exactly once.
 */
class AutoExportLedger(private val file: File) {
    private val exported = LinkedHashSet<String>()
    private var fresh = true

    init {
        load()
    }

    /**
     * Returns artifacts that still need exporting. [pending] items are already
     * queued in memory; [skipped] items exceeded the retry limit.
     */
    @Synchronized
    fun plan(
        body: String,
        pending: Set<String> = emptySet(),
        skipped: Set<String> = emptySet(),
    ): List<AutoExportArtifact> {
        val artifacts = AutoExportPlanner.parseCompletedArtifacts(body)
        if (fresh) {
            artifacts.forEach { exported.add(it.key) }
            fresh = false
            save()
            return emptyList()
        }
        return artifacts.filter { it.key !in exported && it.key !in pending && it.key !in skipped }
    }

    @Synchronized
    fun markExported(key: String) {
        if (exported.add(key)) save()
    }

    @Synchronized
    fun isExported(key: String): Boolean = key in exported

    private fun load() {
        if (!file.isFile) return
        try {
            val root = JSONObject(file.readText(Charsets.UTF_8))
            if (root.optInt("version") != FORMAT_VERSION) return
            val array = root.optJSONArray("exported") ?: return
            for (index in 0 until array.length()) {
                val key = array.optString(index).trim()
                if (key.isNotEmpty()) exported.add(key)
            }
            fresh = false
        } catch (_: Exception) {
            // A corrupted ledger is treated as a fresh baseline to avoid mass export.
            exported.clear()
            fresh = true
        }
    }

    private fun save() {
        try {
            val parent = file.parentFile
            if (parent != null && !parent.exists() && !parent.mkdirs() && !parent.exists()) return
            val array = JSONArray()
            exported.forEach { array.put(it) }
            val payload = JSONObject().apply {
                put("version", FORMAT_VERSION)
                put("exported", array)
            }.toString()
            val temp = File(file.parentFile, file.name + ".tmp")
            temp.writeText(payload, Charsets.UTF_8)
            try {
                Files.move(
                    temp.toPath(),
                    file.toPath(),
                    StandardCopyOption.REPLACE_EXISTING,
                    StandardCopyOption.ATOMIC_MOVE,
                )
            } catch (_: AtomicMoveNotSupportedException) {
                Files.move(temp.toPath(), file.toPath(), StandardCopyOption.REPLACE_EXISTING)
            } catch (_: IOException) {
                if (!temp.renameTo(file)) {
                    file.delete()
                    if (!temp.renameTo(file)) temp.delete()
                }
            }
        } catch (_: Exception) {
            // Persistence is best-effort; the in-memory set still avoids duplicates this run.
        }
    }

    companion object {
        private const val FORMAT_VERSION = 1
    }
}
