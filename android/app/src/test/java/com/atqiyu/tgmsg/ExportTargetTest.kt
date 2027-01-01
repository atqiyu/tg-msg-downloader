package com.atqiyu.tgmsg

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ExportTargetTest {
    @Test
    fun parsesTaskFileUrls() {
        val ref = ExportTarget.parseTaskFileUrl(
            "http://127.0.0.1:8080/api/tasks/abc123/files/media/196/video_196.mp4?inline=1",
        )
        assertEquals("abc123", ref?.taskId)
        assertEquals("media/196/video_196.mp4", ref?.artifactPath)

        val encoded = ExportTarget.parseTaskFileUrl(
            "http://127.0.0.1:8080/api/tasks/t%201/files/media/195/photo%20a.jpg",
        )
        assertEquals("t 1", encoded?.taskId)
        assertEquals("media/195/photo a.jpg", encoded?.artifactPath)

        assertNull(ExportTarget.parseTaskFileUrl("http://127.0.0.1:8080/api/status"))
        assertNull(ExportTarget.parseTaskFileUrl("not a url"))
        assertNull(ExportTarget.parseTaskFileUrl(null))
    }

    @Test
    fun buildsSubFolderFromTaskJsonAndArtifactPath() {
        val body = """
            {"id":"t1","status":"completed","result":{
              "chat_title":"Test Chat","message_id":196,
              "artifacts":[]
            }}
        """.trimIndent()
        assertEquals("Test Chat/197", ExportTarget.subFolderFromTaskJson(body, "media/197/video_197.mp4"))
        assertEquals("Test Chat/196", ExportTarget.subFolderFromTaskJson(body, "message.json"))
        assertEquals("Test Chat/196", ExportTarget.subFolderFromTaskJson(body, "media/196/a.jpg"))
    }

    @Test
    fun buildsSafeSubFoldersAndFallsBack() {
        assertEquals("Test Chat/196", ExportLayout.subFolder("Test Chat", "196"))
        assertEquals("a_b_c_/197", ExportLayout.subFolder("a/b:c?", "197"))
        assertEquals("chat", ExportLayout.subFolder("..", null))
        assertEquals("chat", ExportLayout.subFolder("   ", "not-a-number"))
        assertEquals("chat/197", ExportLayout.subFolderForArtifact(null, null, "media/197/x.mp4"))
        assertEquals("Test Chat/196", ExportLayout.subFolderForArtifact("Test Chat", "196", "message.json"))
        assertEquals("", ExportLayout.normalizeSubFolder("../.."))
        assertEquals("Test Chat/196", ExportLayout.normalizeSubFolder("Test Chat/196/"))
        assertEquals("", ExportLayout.normalizeSubFolder(""))
        val longTitle = "很长的标题".repeat(40)
        assertEquals(80, FileNames.sanitizeFolderName(longTitle, "chat").length)
    }
}
