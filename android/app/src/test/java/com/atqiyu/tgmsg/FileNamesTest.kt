package com.atqiyu.tgmsg

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FileNamesTest {
    @Test
    fun parsesQuotedAndPlainContentDisposition() {
        assertEquals(
            "photo.jpg",
            FileNames.parseContentDispositionFilename("attachment; filename=\"photo.jpg\""),
        )
        assertEquals(
            "report final.pdf",
            FileNames.parseContentDispositionFilename("attachment; filename=\"report final.pdf\"; size=10"),
        )
        assertEquals(
            "plain.txt",
            FileNames.parseContentDispositionFilename("attachment; filename=plain.txt"),
        )
        assertEquals(
            "a\\\"b.txt",
            FileNames.parseContentDispositionFilename("attachment; filename=\"a\\\\\\\"b.txt\""),
        )
        assertNull(FileNames.parseContentDispositionFilename(null))
        assertNull(FileNames.parseContentDispositionFilename("attachment"))
    }

    @Test
    fun prefersRfc5987ExtendedFilename() {
        val header = "attachment; filename=\"fallback.txt\"; filename*=UTF-8''%E4%B8%AD%E6%96%87%20file.txt"
        assertEquals("中文 file.txt", FileNames.parseContentDispositionFilename(header))
        assertEquals(
            "测试.apk",
            FileNames.parseContentDispositionFilename("attachment; filename*=utf-8'zh-CN'%E6%B5%8B%E8%AF%95.apk"),
        )
    }

    @Test
    fun extractsFilenameFromUrlPreservingPlus() {
        assertEquals(
            "a+b 文件.mp4",
            FileNames.filenameFromUrl("http://127.0.0.1:8080/api/tasks/1/files/a+b%20%E6%96%87%E4%BB%B6.mp4?inline=0"),
        )
        assertNull(FileNames.filenameFromUrl("http://127.0.0.1:8080/"))
        assertNull(FileNames.filenameFromUrl(null))
    }

    @Test
    fun sanitizesUnsafeNamesAndPreservesExtension() {
        assertEquals("a_b_c_.jpg", FileNames.sanitizeDisplayName("a/b:c?.jpg"))
        assertEquals("fallback", FileNames.sanitizeDisplayName("  ..  ", "fallback"))
        assertEquals("..hidden", FileNames.sanitizeDisplayName("..hidden"))
        assertEquals("正常文件.zip", FileNames.sanitizeDisplayName("正常文件.zip"))
        val longName = "x".repeat(250) + ".mp4"
        val sanitized = FileNames.sanitizeDisplayName(longName)
        assertEquals(180, sanitized.length)
        assertEquals(true, sanitized.endsWith(".mp4"))
    }

    @Test
    fun mapsCommonMimeTypesAndExportKinds() {
        assertEquals("image/jpeg", FileNames.mimeTypeForName("PHOTO.JPG"))
        assertEquals("video/mp4", FileNames.mimeTypeForName("clip.mp4"))
        assertEquals("application/json", FileNames.mimeTypeForName("message.json"))
        assertEquals("application/octet-stream", FileNames.mimeTypeForName("noext"))
        assertEquals(ExportKind.IMAGE, ExportKind.forMime("image/png"))
        assertEquals(ExportKind.VIDEO, ExportKind.forMime("video/mp4"))
        assertEquals(ExportKind.DOWNLOAD, ExportKind.forMime("audio/mpeg"))
        assertEquals(ExportKind.DOWNLOAD, ExportKind.forMime("application/json"))
        assertEquals("Pictures/tgmsgdown", ExportKind.IMAGE.relativeDir)
        assertEquals("Movies/tgmsgdown", ExportKind.VIDEO.relativeDir)
        assertEquals("Download/tgmsgdown", ExportKind.DOWNLOAD.relativeDir)
    }
}
