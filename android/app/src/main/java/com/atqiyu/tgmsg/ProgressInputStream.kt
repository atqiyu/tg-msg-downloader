package com.atqiyu.tgmsg

import java.io.FilterInputStream
import java.io.InputStream

/** Counts compressed asset bytes read; listener fires at most every 64 KiB. */
class ProgressInputStream(
    input: InputStream,
    private val totalBytes: Long,
    private val listener: (Long) -> Unit,
) : FilterInputStream(input) {
    private var count = 0L
    private var lastReported = 0L

    override fun read(): Int {
        val value = super.read()
        if (value >= 0) bump(1)
        return value
    }

    override fun read(b: ByteArray): Int = read(b, 0, b.size)

    override fun read(b: ByteArray, off: Int, len: Int): Int {
        val read = super.read(b, off, len)
        if (read > 0) bump(read.toLong())
        return read
    }

    override fun skip(n: Long): Long {
        val skipped = super.skip(n)
        if (skipped > 0) bump(skipped)
        return skipped
    }

    private fun bump(delta: Long) {
        count += delta
        if (count - lastReported >= 64 * 1024 || (totalBytes > 0 && count >= totalBytes)) {
            lastReported = count
            listener(if (totalBytes > 0) (count * 1000 / totalBytes).coerceIn(0, 1000) else 0)
        }
    }
}
