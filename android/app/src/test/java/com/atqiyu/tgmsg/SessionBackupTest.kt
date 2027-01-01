package com.atqiyu.tgmsg

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files

class SessionBackupCodecTest {
    private fun sampleBackup(): SessionBackupData {
        val session = "SQLite format 3\u0000".toByteArray(Charsets.ISO_8859_1) + ByteArray(128) { it.toByte() }
        return SessionBackupData(
            apiId = 123456,
            apiHash = "0123456789abcdef0123456789abcdef",
            sessionName = "tgmsg",
            sessionBytes = session,
            exportedAt = "2027-01-01T19:00:00+08:00",
            appVersion = "0.9.0",
        )
    }

    @Test
    fun roundTripPreservesCredentialsAndSession() {
        val data = sampleBackup()
        val password = "correct horse battery".toCharArray()
        val encrypted = SessionBackup.encode(data, password, iterations = 50_000)
        assertArrayEquals(SessionBackup.MAGIC.toByteArray(Charsets.US_ASCII), encrypted.copyOfRange(0, 8))
        assertFalse(encrypted.toString(Charsets.ISO_8859_1).contains("0123456789abcdef"))
        val decoded = SessionBackup.decode(encrypted, password)
        assertEquals(data.apiId, decoded.apiId)
        assertEquals(data.apiHash, decoded.apiHash)
        assertEquals(data.sessionName, decoded.sessionName)
        assertEquals(data.exportedAt, decoded.exportedAt)
        assertEquals(data.appVersion, decoded.appVersion)
        assertArrayEquals(data.sessionBytes, decoded.sessionBytes)
    }

    @Test
    fun rejectsShortPasswordsAndWrongPasswords() {
        val data = sampleBackup()
        var failed = false
        try {
            SessionBackup.encode(data, "short".toCharArray())
        } catch (_: SessionBackupException) {
            failed = true
        }
        assertTrue(failed)

        val encrypted = SessionBackup.encode(data, "password-123".toCharArray(), iterations = 50_000)
        var wrongFailed = false
        try {
            SessionBackup.decode(encrypted, "password-124".toCharArray())
        } catch (exc: SessionBackupException) {
            wrongFailed = true
            assertEquals("密码错误或备份文件已损坏", exc.message)
        }
        assertTrue(wrongFailed)
    }

    @Test
    fun rejectsTamperedAndMalformedFiles() {
        val data = sampleBackup()
        val password = "password-123".toCharArray()
        val encrypted = SessionBackup.encode(data, password, iterations = 50_000)
        val tampered = encrypted.copyOf()
        tampered[tampered.size - 1] = (tampered[tampered.size - 1].toInt() xor 0x55).toByte()
        var failed = false
        try {
            SessionBackup.decode(tampered, password)
        } catch (_: SessionBackupException) {
            failed = true
        }
        assertTrue(failed)

        failed = false
        try {
            SessionBackup.decode("not-a-backup".toByteArray(), password)
        } catch (_: SessionBackupException) {
            failed = true
        }
        assertTrue(failed)
    }
}

class SessionBackupStorageTest {
    @Test
    fun normalizesSessionNamesAndRejectsTraversal() {
        assertEquals("tgmsg", SessionBackup.normalizeSessionName(null))
        assertEquals("tgmsg", SessionBackup.normalizeSessionName("tgmsg.session"))
        assertEquals("user-1_x", SessionBackup.normalizeSessionName("user-1_x"))
        for (bad in listOf("../evil", "a/b", "..", ".hidden", "a b", "")) {
            if (bad.isEmpty()) continue
            var failed = false
            try {
                SessionBackup.normalizeSessionName(bad)
            } catch (_: SessionBackupException) {
                failed = true
            }
            assertTrue("expected rejection for $bad", failed)
        }
    }

    @Test
    fun importsSessionAndUpdatesConfigWhilePreservingOtherKeys() {
        val root = Files.createTempDirectory("tgmsg-session-test").toFile()
        try {
            val dirs = AppPaths(root)
            dirs.ensureBaseDirs()
            File(dirs.data, "config.yaml").writeText(
                """
                # existing config
                api_id: 1
                api_hash: "oldhash"
                session: old
                output_dir: "my-output"
                proxy: "socks5://127.0.0.1:7890"
                connections: 12
                """.trimIndent() + "\n",
            )
            val session = "SQLite format 3\u0000".toByteArray(Charsets.ISO_8859_1) + ByteArray(64) { 7 }
            val backup = SessionBackupData(
                apiId = 999,
                apiHash = "newhash",
                sessionName = "tgmsg",
                sessionBytes = session,
                exportedAt = "",
                appVersion = "0.9.0",
            )
            SessionBackup.importBackup(dirs, backup)
            val config = SessionBackup.readConfig(dirs.data)
            assertEquals("999", config["api_id"])
            assertEquals("newhash", config["api_hash"])
            assertEquals("tgmsg", config["session"])
            assertEquals("my-output", config["output_dir"])
            assertEquals("socks5://127.0.0.1:7890", config["proxy"])
            assertEquals("12", config["connections"])
            val target = File(dirs.data, "tgmsg.session")
            assertTrue(target.isFile)
            assertArrayEquals(session, target.readBytes())
            assertFalse(File(dirs.data, "tgmsg.session-journal").exists())
        } finally {
            root.deleteRecursively()
        }
    }
}
