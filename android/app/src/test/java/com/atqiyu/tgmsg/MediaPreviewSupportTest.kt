package com.atqiyu.tgmsg

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaPreviewSupportTest {
    @Test
    fun normalizeExportLocationParsesExportedPaths() {
        val video = MediaPreviewSupport.normalizeExportLocation(
            "Movies/tgmsgdown/Test Chat/100/clip.mp4",
        )!!
        assertEquals("video", video.kind)
        assertEquals("Movies/tgmsgdown/Test Chat/100/", video.relativePath)
        assertEquals("clip.mp4", video.displayName)
        assertEquals("video/mp4", video.mime)

        val image = MediaPreviewSupport.normalizeExportLocation(
            "Pictures/tgmsgdown/相册/7/photo.jpg",
        )!!
        assertEquals("image", image.kind)
        assertEquals("image/jpeg", image.mime)

        val audio = MediaPreviewSupport.normalizeExportLocation(
            "Download/tgmsgdown/chat/8/song.mp3",
        )!!
        assertEquals("download", audio.kind)
        assertEquals("audio/mpeg", audio.mime)

        val normalized = MediaPreviewSupport.normalizeExportLocation(
            "/Movies/tgmsgdown/chat/1/a.mp4",
        )!!
        assertEquals("Movies/tgmsgdown/chat/1/a.mp4", normalized.path)
    }

    @Test
    fun normalizeExportLocationRejectsUnsafeOrUnknownLocations() {
        assertNull(MediaPreviewSupport.normalizeExportLocation(null))
        assertNull(MediaPreviewSupport.normalizeExportLocation(""))
        assertNull(MediaPreviewSupport.normalizeExportLocation("Movies"))
        assertNull(MediaPreviewSupport.normalizeExportLocation("Movies/../secret.mp4"))
        assertNull(MediaPreviewSupport.normalizeExportLocation("DCIM/photo.jpg"))
        assertNull(MediaPreviewSupport.normalizeExportLocation("Movies/a//b.mp4"))
        assertNull(MediaPreviewSupport.normalizeExportLocation("Movies/./a.mp4"))
    }

    @Test
    fun parseRangeHandlesStandardSingleRanges() {
        assertTrue(MediaPreviewSupport.parseRange(null, 100) is MediaPreviewSupport.RangeResult.None)
        val partial = MediaPreviewSupport.parseRange("bytes=0-9", 100)
        assertEquals(MediaPreviewSupport.RangeResult.Partial(0, 9), partial)
        val openEnd = MediaPreviewSupport.parseRange("bytes=50-", 100)
        assertEquals(MediaPreviewSupport.RangeResult.Partial(50, 99), openEnd)
        val clamped = MediaPreviewSupport.parseRange("bytes=90-500", 100)
        assertEquals(MediaPreviewSupport.RangeResult.Partial(90, 99), clamped)
        val suffix = MediaPreviewSupport.parseRange("bytes=-10", 100)
        assertEquals(MediaPreviewSupport.RangeResult.Partial(90, 99), suffix)
        val suffixLarge = MediaPreviewSupport.parseRange("bytes=-500", 100)
        assertEquals(MediaPreviewSupport.RangeResult.Partial(0, 99), suffixLarge)
    }

    @Test
    fun parseRangeRejectsUnsatisfiableAndMalformedRanges() {
        assertTrue(
            MediaPreviewSupport.parseRange("bytes=100-", 100)
                is MediaPreviewSupport.RangeResult.Unsatisfiable,
        )
        assertTrue(
            MediaPreviewSupport.parseRange("bytes=10-5", 100)
                is MediaPreviewSupport.RangeResult.Unsatisfiable,
        )
        assertTrue(
            MediaPreviewSupport.parseRange("bytes=0-0", 0)
                is MediaPreviewSupport.RangeResult.Unsatisfiable,
        )
        assertTrue(
            MediaPreviewSupport.parseRange("bytes=abc-def", 100)
                is MediaPreviewSupport.RangeResult.Unsatisfiable,
        )
        assertTrue(
            MediaPreviewSupport.parseRange("bytes=0-1,5-9", 100)
                is MediaPreviewSupport.RangeResult.None,
        )
        assertTrue(
            MediaPreviewSupport.parseRange("items=0-1", 100)
                is MediaPreviewSupport.RangeResult.None,
        )
    }
}
