package com.atqiyu.tgmsg

import org.json.JSONArray
import org.json.JSONObject
import java.net.URI
import java.net.URLDecoder
import java.net.URLEncoder

data class TaskFileRef(
    val taskId: String,
    val artifactPath: String,
)

/** Resolves export folders and reports exported artifacts back to the local service. */
object ExportTarget {
    fun parseTaskFileUrl(rawUrl: String?): TaskFileRef? {
        if (rawUrl.isNullOrBlank()) return null
        val rawPath = try {
            URI(rawUrl).rawPath
        } catch (_: Exception) {
            return null
        } ?: return null
        val segments = rawPath.split('/')
        if (segments.size < 6 || segments[1] != "api" || segments[2] != "tasks" || segments[4] != "files") {
            return null
        }
        val taskId = decodeSegment(segments[3]) ?: return null
        val artifactPath = segments.subList(5, segments.size).joinToString("/") { decodeSegment(it) ?: it }
        if (taskId.isEmpty() || artifactPath.isEmpty()) return null
        return TaskFileRef(taskId, artifactPath)
    }

    fun subFolderFromTaskJson(body: String, artifactPath: String?): String? {
        return try {
            val result = JSONObject(body).optJSONObject("result") ?: return null
            val chatTitle = result.optString("chat_title")
            val targetId = scalarString(result.opt("message_id"))
            ExportLayout.subFolderForArtifact(chatTitle, targetId, artifactPath)
        } catch (_: Exception) {
            null
        }
    }

    fun resolveSubFolder(port: Int, token: String, ref: TaskFileRef?): String {
        if (ref == null) return ExportLayout.subFolder(null, null)
        return try {
            val path = "/api/tasks/${URLEncoder.encode(ref.taskId, "UTF-8")}"
            val response = LocalApi.request(port, token, "GET", path, 3000)
            if (response.code == 200) {
                subFolderFromTaskJson(response.body, ref.artifactPath)
                    ?: ExportLayout.subFolderForArtifact(null, null, ref.artifactPath)
            } else {
                ExportLayout.subFolderForArtifact(null, null, ref.artifactPath)
            }
        } catch (_: Exception) {
            ExportLayout.subFolderForArtifact(null, null, ref.artifactPath)
        }
    }

    fun markExported(
        port: Int,
        token: String,
        taskId: String,
        artifactPath: String,
        location: String,
    ): Boolean {
        return try {
            val item = JSONObject().apply {
                put("path", artifactPath)
                put("location", location)
            }
            val payload = JSONObject().put("items", JSONArray().put(item)).toString()
            val path = "/api/tasks/${URLEncoder.encode(taskId, "UTF-8")}/exports"
            val response = LocalApi.request(port, token, "POST", path, 5000, payload)
            response.code in 200..299
        } catch (_: Exception) {
            false
        }
    }

    private fun scalarString(value: Any?): String? = when (value) {
        null, JSONObject.NULL -> null
        is Number -> value.toLong().toString()
        is String -> value.trim().ifEmpty { null }
        else -> null
    }

    private fun decodeSegment(value: String): String? = try {
        URLDecoder.decode(value, "UTF-8")
    } catch (_: Exception) {
        null
    }
}
