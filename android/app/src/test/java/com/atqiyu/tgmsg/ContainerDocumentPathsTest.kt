package com.atqiyu.tgmsg

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class ContainerDocumentPathsTest {
    @get:Rule
    val temp = TemporaryFolder()

    @Test
    fun documentIdMapsRootAndNestedFiles() {
        val base = temp.newFolder("data")
        val config = temp.newFile("data/config.yaml")
        val nestedDir = temp.newFolder("data/output/频道 1/42")
        val media = temp.newFile("data/output/频道 1/42/clip.mp4")
        assertNotNull(config)
        assertNotNull(media)
        assertNotNull(nestedDir)

        assertEquals("root", ContainerDocumentPaths.documentIdFor(base, base))
        assertEquals(
            "root/config.yaml",
            ContainerDocumentPaths.documentIdFor(base, config),
        )
        assertEquals(
            "root/output/频道 1/42/clip.mp4",
            ContainerDocumentPaths.documentIdFor(base, media),
        )
        assertEquals(
            "root",
            ContainerDocumentPaths.documentIdFor(base, base),
        )
    }

    @Test
    fun resolveRejectsTraversalAndForeignPaths() {
        val base = temp.newFolder("data")
        val nested = temp.newFolder("data/output/1")
        val file = temp.newFile("data/output/1/a.txt")
        assertNotNull(nested)
        assertNotNull(file)

        assertEquals(base.canonicalFile, ContainerDocumentPaths.resolve(base, "root"))
        assertEquals(
            file.canonicalFile,
            ContainerDocumentPaths.resolve(base, "root/output/1/a.txt"),
        )
        assertNull(ContainerDocumentPaths.resolve(base, null))
        assertNull(ContainerDocumentPaths.resolve(base, "other/root"))
        assertNull(ContainerDocumentPaths.resolve(base, "root/../outside.txt"))
        assertNull(ContainerDocumentPaths.resolve(base, "root/a/../b"))
        assertNull(ContainerDocumentPaths.resolve(base, "root/a//b"))
        assertNull(ContainerDocumentPaths.resolve(base, "root/"))
        assertNull(ContainerDocumentPaths.resolve(base, "root\\config.yaml"))

        val outside = temp.newFile("secret.txt")
        assertNotNull(outside)
        assertNull(ContainerDocumentPaths.resolve(base, "root/../secret.txt"))
        assertNull(ContainerDocumentPaths.documentIdFor(base, outside))
    }

    @Test
    fun displayNameValidationRejectsSeparators() {
        assertTrue(ContainerDocumentPaths.isValidDisplayName("config.yaml"))
        assertTrue(ContainerDocumentPaths.isValidDisplayName("中文 文件名.mp4"))
        assertFalse(ContainerDocumentPaths.isValidDisplayName(null))
        assertFalse(ContainerDocumentPaths.isValidDisplayName(""))
        assertFalse(ContainerDocumentPaths.isValidDisplayName("   "))
        assertFalse(ContainerDocumentPaths.isValidDisplayName("."))
        assertFalse(ContainerDocumentPaths.isValidDisplayName(".."))
        assertFalse(ContainerDocumentPaths.isValidDisplayName("a/b"))
        assertFalse(ContainerDocumentPaths.isValidDisplayName("a\\b"))
        assertFalse(ContainerDocumentPaths.isValidDisplayName("a\u0000b"))
        assertFalse(ContainerDocumentPaths.isValidDisplayName("a".repeat(256)))
    }
}
