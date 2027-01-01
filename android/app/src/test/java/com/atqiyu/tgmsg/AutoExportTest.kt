package com.atqiyu.tgmsg

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class AutoExportTest {
    private fun tasksJson(vararg tasks: String): String =
        """{"tasks":[${tasks.joinToString(",")}]}"""

    private fun task(id: String, status: String, artifacts: String = ""): String {
        val result = if (artifacts.isEmpty()) "null" else """{"artifacts":[$artifacts]}"""
        return """{"id":"$id","status":"$status","result":$result}"""
    }

    private fun artifact(path: String, name: String, mime: String, url: String = "/api/tasks/x/files/$path"): String =
        """{"path":"$path","name":"$name","mime":"$mime","kind":"media","url":"$url"}"""

    private fun tempLedgerFile(): File {
        val dir = Files.createTempDirectory("tgmsg-auto-export-test").toFile()
        return File(dir, "meta/auto_export.json")
    }

    @Test
    fun parsesOnlyCompletedTaskArtifacts() {
        val body = tasksJson(
            task(
                "t1",
                "completed",
                listOf(
                    artifact("media/195/photo_195.jpg", "photo_195.jpg", "image/jpeg"),
                    artifact("message.json", "message.json", "application/json"),
                ).joinToString(","),
            ),
            task("t2", "running"),
            task("t3", "failed"),
            task("t4", "cancelled"),
            task("t5", "completed"),
        )

        val artifacts = AutoExportPlanner.parseCompletedArtifacts(body)

        assertEquals(2, artifacts.size)
        assertEquals("t1:media/195/photo_195.jpg", artifacts[0].key)
        assertEquals("t1", artifacts[0].taskId)
        assertEquals("photo_195.jpg", artifacts[0].name)
        assertEquals("image/jpeg", artifacts[0].mime)
        assertEquals("/api/tasks/x/files/media/195/photo_195.jpg", artifacts[0].url)
        assertEquals("t1:message.json", artifacts[1].key)
        assertEquals("application/json", artifacts[1].mime)
    }

    @Test
    fun carriesChatTitleAndPerArtifactMessageIdForFolderLayout() {
        val body = tasksJson(
            """{"id":"t9","status":"completed","result":{"chat_title":"atqiyu_test_cloud","message_id":196,"artifacts":[
                {"path":"media/196/video_196.mp4","name":"video_196.mp4","mime":"video/mp4","kind":"media","url":"/api/tasks/t9/files/media/196/video_196.mp4"},
                {"path":"media/197/video_197.mp4","name":"video_197.mp4","mime":"video/mp4","kind":"media","url":"/api/tasks/t9/files/media/197/video_197.mp4"},
                {"path":"album.json","name":"album.json","mime":"application/json","kind":"metadata","url":"/api/tasks/t9/files/album.json"}
            ]}}""",
        )

        val artifacts = AutoExportPlanner.parseCompletedArtifacts(body)

        assertEquals(
            listOf("atqiyu_test_cloud/196", "atqiyu_test_cloud/197", "atqiyu_test_cloud/196"),
            artifacts.map { it.subFolder },
        )
        assertEquals(listOf("media", "media", "metadata"), artifacts.map { it.kind })
        assertEquals("atqiyu_test_cloud", artifacts[0].chatTitle)
        assertEquals("196", artifacts[0].targetMessageId)
    }

    @Test
    fun ignoresArtifactsWithoutPathOrUrlAndDeduplicatesByKey() {
        val body = tasksJson(
            task(
                "t1",
                "completed",
                listOf(
                    artifact("media/a.jpg", "a.jpg", "image/jpeg", ""),
                    artifact("", "empty.jpg", "image/jpeg"),
                    artifact("media/b.jpg", "b.jpg", "image/jpeg"),
                    artifact("media/b.jpg", "b.jpg", "image/jpeg"),
                ).joinToString(","),
            ),
        )

        val artifacts = AutoExportPlanner.parseCompletedArtifacts(body)

        assertEquals(listOf("t1:media/b.jpg"), artifacts.map { it.key })
    }

    @Test
    fun firstPlanBaselinesExistingCompletedTasksThenExportsNewOnes() {
        val file = tempLedgerFile()
        try {
            val ledger = AutoExportLedger(file)
            val oldTask = tasksJson(
                task(
                    "old",
                    "completed",
                    artifact("media/1/a.jpg", "a.jpg", "image/jpeg"),
                ),
            )

            assertEquals(0, ledger.plan(oldTask).size)
            assertTrue(file.isFile)
            assertEquals(0, ledger.plan(oldTask).size)

            val withNewTask = tasksJson(
                task("old", "completed", artifact("media/1/a.jpg", "a.jpg", "image/jpeg")),
                task("new", "completed", artifact("media/2/b.mp4", "b.mp4", "video/mp4")),
            )
            val planned = ledger.plan(withNewTask)
            assertEquals(listOf("new:media/2/b.mp4"), planned.map { it.key })

            // Still unexported until marked; pending keys are not returned twice.
            assertEquals(0, ledger.plan(withNewTask, pending = setOf("new:media/2/b.mp4")).size)
            assertEquals(0, ledger.plan(withNewTask, skipped = setOf("new:media/2/b.mp4")).size)

            ledger.markExported("new:media/2/b.mp4")
            assertTrue(ledger.isExported("new:media/2/b.mp4"))
            assertEquals(0, ledger.plan(withNewTask).size)
        } finally {
            deleteTempRoot(file)
        }
    }

    @Test
    fun exportedStateSurvivesReload() {
        val file = tempLedgerFile()
        try {
            val first = AutoExportLedger(file)
            first.plan(tasksJson())
            first.markExported("t1:message.txt")
            assertTrue(file.isFile)

            val second = AutoExportLedger(file)
            assertTrue(second.isExported("t1:message.txt"))
            val body = tasksJson(
                task("t1", "completed", artifact("message.txt", "message.txt", "text/plain")),
            )
            assertEquals(0, second.plan(body).size)
        } finally {
            deleteTempRoot(file)
        }
    }

    @Test
    fun corruptedLedgerFallsBackToBaselineWithoutMassExport() {
        val file = tempLedgerFile()
        try {
            file.parentFile?.mkdirs()
            file.writeText("not-json", Charsets.UTF_8)
            val ledger = AutoExportLedger(file)
            val body = tasksJson(
                task("old", "completed", artifact("media/1/a.jpg", "a.jpg", "image/jpeg")),
            )
            assertEquals(0, ledger.plan(body).size)
            assertFalse(ledger.isExported("old:media/2/missing.jpg"))
            assertEquals(0, ledger.plan(body).size)
        } finally {
            deleteTempRoot(file)
        }
    }

    private fun deleteTempRoot(file: File) {
        val root = file.parentFile?.parentFile ?: file.parentFile
        try {
            root?.deleteRecursively()
        } catch (_: Exception) {
            // Best effort cleanup for temp directories.
        }
    }
}
