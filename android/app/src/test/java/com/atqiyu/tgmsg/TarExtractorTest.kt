package com.atqiyu.tgmsg

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeFalse
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.util.zip.GZIPOutputStream

class TarExtractorTest {
    @Test
    fun extractsFilesDirectoriesAndPaxPath() {
        val output = Files.createTempDirectory("tgmsg-tar-test")
        try {
            val paxData = "path=very/long/path/中文文件.txt".toByteArray(Charsets.UTF_8)
            val tar = ByteArrayOutputStream()
            writeEntry(tar, "dir/", ByteArray(0), type = '5', mode = 0x1ED)
            writeEntry(tar, "dir/a.txt", "hello".toByteArray(), mode = 0x1A4)
            writePaxHeader(tar, paxData)
            writeEntry(tar, "ignored-name", "pax content".toByteArray(), mode = 0x1A4)
            writeEntry(tar, "zero.bin", ByteArray(0))
            TarExtractor.extractGzipTar(ByteArrayInputStream(gzip(tar.toByteArray())), output)

            assertEquals("hello", output.resolve("dir/a.txt").toFile().readText())
            assertEquals(
                "pax content",
                output.resolve("very/long/path/中文文件.txt").toFile().readText(),
            )
            assertEquals(0, output.resolve("zero.bin").toFile().length())
        } finally {
            output.toFile().deleteRecursively()
        }
    }

    @Test
    fun rejectsPathTraversalAndAbsolutePaths() {
        for (bad in listOf("../evil.txt", "a/../../evil.txt", "/abs.txt")) {
            val output = Files.createTempDirectory("tgmsg-tar-test")
            try {
                val tar = ByteArrayOutputStream()
                writeEntry(tar, bad, "x".toByteArray())
                var failed = false
                try {
                    TarExtractor.extractGzipTar(ByteArrayInputStream(gzip(tar.toByteArray())), output)
                } catch (_: IOException) {
                    failed = true
                }
                assertTrue("expected rejection for $bad", failed)
                assertTrue(!File(output.toFile().parentFile, "evil.txt").exists())
            } finally {
                output.toFile().deleteRecursively()
            }
        }
    }

    @Test
    fun createsSymlinkWhenSupported() {
        assumeFalse(System.getProperty("os.name").orEmpty().lowercase().contains("win"))
        val output = Files.createTempDirectory("tgmsg-tar-test")
        try {
            val tar = ByteArrayOutputStream()
            writeEntry(tar, "real.txt", "data".toByteArray())
            writeEntry(tar, "link.txt", ByteArray(0), type = '2', linkName = "real.txt")
            TarExtractor.extractGzipTar(ByteArrayInputStream(gzip(tar.toByteArray())), output)
            val link = output.resolve("link.txt")
            assertTrue(Files.isSymbolicLink(link))
            assertEquals("data", Files.readAllBytes(link).toString(Charsets.UTF_8))
        } finally {
            output.toFile().deleteRecursively()
        }
    }

    @Test
    fun handlesHardlinkWithCopyFallback() {
        val output = Files.createTempDirectory("tgmsg-tar-test")
        try {
            val tar = ByteArrayOutputStream()
            writeEntry(tar, "source.bin", "hardlink-data".toByteArray())
            writeEntry(tar, "copy.bin", ByteArray(0), type = '1', linkName = "source.bin")
            TarExtractor.extractGzipTar(ByteArrayInputStream(gzip(tar.toByteArray())), output)
            assertArrayEquals(
                "hardlink-data".toByteArray(),
                Files.readAllBytes(output.resolve("copy.bin")),
            )
        } finally {
            output.toFile().deleteRecursively()
        }
    }

    @Test
    fun paxSizeOverrideIsHonored() {
        val output = Files.createTempDirectory("tgmsg-tar-test")
        try {
            val tar = ByteArrayOutputStream()
            val data = "12345".toByteArray()
            writePaxHeader(tar, "size=5".toByteArray())
            writeEntry(tar, "size.bin", data, headerSizeOverride = 0)
            TarExtractor.extractGzipTar(ByteArrayInputStream(gzip(tar.toByteArray())), output)
            assertEquals("12345", output.resolve("size.bin").toFile().readText())
        } finally {
            output.toFile().deleteRecursively()
        }
    }

    private fun gzip(data: ByteArray): ByteArray {
        val out = ByteArrayOutputStream()
        GZIPOutputStream(out).use { it.write(data) }
        return out.toByteArray()
    }

    private fun writePaxHeader(tar: ByteArrayOutputStream, payload: ByteArray) {
        var length = payload.size + 3
        while (true) {
            val record = "$length ".toByteArray() + payload + "\n".toByteArray()
            if (record.size == length) break
            length = record.size
        }
        val record = "$length ".toByteArray() + payload + "\n".toByteArray()
        writeEntry(tar, "PaxHeader", record, type = 'x')
    }

    private fun writeEntry(
        out: ByteArrayOutputStream,
        name: String,
        data: ByteArray,
        type: Char = '0',
        mode: Int = 0x1A4,
        linkName: String = "",
        headerSizeOverride: Int? = null,
    ) {
        val header = ByteArray(512)
        putString(header, 0, 100, name)
        putOctal(header, 100, 8, mode.toLong())
        putOctal(header, 108, 8, 0)
        putOctal(header, 116, 8, 0)
        putOctal(header, 124, 12, (headerSizeOverride ?: data.size).toLong())
        putOctal(header, 136, 12, 0)
        for (index in 148 until 156) header[index] = ' '.code.toByte()
        header[156] = type.code.toByte()
        putString(header, 157, 100, linkName)
        putString(header, 257, 6, "ustar")
        putString(header, 263, 2, "00")
        var checksum = 0
        for (byte in header) checksum += byte.toInt() and 0xFF
        putOctal(header, 148, 8, checksum.toLong())
        out.write(header)
        if (data.isNotEmpty()) {
            out.write(data)
            val padding = (512 - data.size % 512) % 512
            if (padding > 0) out.write(ByteArray(padding))
        }
    }

    private fun putString(buffer: ByteArray, offset: Int, length: Int, value: String) {
        val bytes = value.toByteArray(Charsets.UTF_8)
        System.arraycopy(bytes, 0, buffer, offset, minOf(bytes.size, length))
    }

    private fun putOctal(buffer: ByteArray, offset: Int, length: Int, value: Long) {
        val text = value.toString(8).padStart(length - 1, '0')
        putString(buffer, offset, length - 1, text)
        buffer[offset + length - 1] = 0
    }
}
