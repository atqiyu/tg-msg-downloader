package com.atqiyu.tgmsg

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream

class ProgressInputStreamTest {
    @Test
    fun reportsFinalPermilleAndCountsBytes() {
        val data = ByteArray(200_000) { it.toByte() }
        val updates = ArrayList<Long>()
        ProgressInputStream(ByteArrayInputStream(data), data.size.toLong()) {
            updates.add(it)
        }.use { stream ->
            val buffer = ByteArray(16 * 1024)
            while (stream.read(buffer) >= 0) {
                // consume
            }
        }
        assertEquals(1000L, updates.last())
        assertTrue(updates.size >= 2)
    }

    @Test
    fun handlesUnknownTotalSize() {
        val updates = ArrayList<Long>()
        ProgressInputStream(ByteArrayInputStream(ByteArray(70_000)), 0) {
            updates.add(it)
        }.use { stream ->
            stream.readBytes()
        }
        assertEquals(listOf(0L), updates)
    }
}
