package com.atqiyu.tgmsg

import java.io.BufferedInputStream
import java.io.EOFException
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.nio.file.Files
import java.nio.file.LinkOption
import java.nio.file.Path
import java.nio.file.Paths
import java.nio.file.attribute.PosixFilePermission
import java.util.concurrent.CancellationException
import java.util.zip.GZIPInputStream

/**
 * Streaming extractor for .tar.gz archives (ustar + PAX extended headers).
 * Supports regular files, directories, symlinks and hardlinks; rejects paths
 * that escape the target directory.
 */
object TarExtractor {
    private const val BLOCK = 512
    private const val BUFFER = 128 * 1024

    fun extractGzipTar(
        input: InputStream,
        destination: Path,
        isCancelled: () -> Boolean = { false },
    ) {
        Files.createDirectories(destination)
        val root = destination.toAbsolutePath().normalize()
        GZIPInputStream(BufferedInputStream(input, BUFFER), BUFFER).use { gzip ->
            extractTar(gzip, root, isCancelled)
        }
    }

    private fun extractTar(tar: InputStream, root: Path, isCancelled: () -> Boolean) {
        val globalPax = HashMap<String, String>()
        var nextPax = HashMap<String, String>()
        var longName: String? = null
        var longLink: String? = null
        val pendingHardlinks = ArrayList<Pair<Path, Path>>()
        val buffer = ByteArray(BUFFER)

        while (true) {
            if (isCancelled()) throw CancellationException("解压已取消")
            val header = readBlock(tar) ?: break
            if (header.all { it == 0.toByte() }) break

            val rawName = parseString(header, 0, 100)
            val prefix = parseString(header, 345, 155)
            val headerName = if (prefix.isNotEmpty()) "$prefix/$rawName" else rawName
            val mode = parseMode(header, 100, 8)
            val headerSize = parseSize(header, 124, 12)
            val type = header[156].toInt().and(0xFF).toChar()
            val headerLink = parseString(header, 157, 100)

            when (type) {
                'x' -> {
                    nextPax = parsePax(readData(tar, headerSize))
                    skipPadding(tar, headerSize)
                    continue
                }
                'g' -> {
                    globalPax.putAll(parsePax(readData(tar, headerSize)))
                    skipPadding(tar, headerSize)
                    continue
                }
                'L' -> {
                    longName = readData(tar, headerSize).toString(Charsets.UTF_8).trimEnd('\u0000', '\n')
                    skipPadding(tar, headerSize)
                    continue
                }
                'K' -> {
                    longLink = readData(tar, headerSize).toString(Charsets.UTF_8).trimEnd('\u0000', '\n')
                    skipPadding(tar, headerSize)
                    continue
                }
            }

            val pax = if (globalPax.isEmpty()) nextPax else HashMap(globalPax).apply { putAll(nextPax) }
            val name = pax["path"]?.takeIf { it.isNotEmpty() } ?: longName ?: headerName
            val linkName = pax["linkpath"]?.takeIf { it.isNotEmpty() } ?: longLink ?: headerLink
            val size = pax["size"]?.toLongOrNull() ?: headerSize
            nextPax = HashMap()
            longName = null
            longLink = null

            if (size < 0) throw IOException("无效的归档条目大小: $name")
            val target = resolveTarget(root, name) ?: run {
                skipData(tar, size)
                continue
            }

            when (type) {
                '5' -> {
                    ensureParents(root, target)
                    Files.createDirectories(target)
                    setMode(target, mode, defaultMode = 0x1ED)
                    skipData(tar, size)
                }
                '2' -> {
                    ensureParents(root, target)
                    Files.deleteIfExists(target)
                    if (linkName.isEmpty()) throw IOException("符号链接缺少目标: $name")
                    try {
                        Files.createSymbolicLink(target, Paths.get(linkName))
                    } catch (exc: Exception) {
                        throw IOException("无法创建符号链接 $name -> $linkName: ${exc.message}", exc)
                    }
                    skipData(tar, size)
                }
                '1' -> {
                    val linkTarget = resolveTarget(root, linkName)
                        ?: throw IOException("硬链接目标无效: $linkName")
                    pendingHardlinks.add(target to linkTarget)
                    skipData(tar, size)
                }
                '0', '\u0000', '7' -> {
                    ensureParents(root, target)
                    if (Files.isSymbolicLink(target) || Files.isDirectory(target, LinkOption.NOFOLLOW_LINKS)) {
                        deleteRecursively(target)
                    }
                    Files.createDirectories(target.parent)
                    FileOutputStream(target.toFile()).use { out ->
                        copyExact(tar, out, size, buffer, isCancelled)
                    }
                    skipPadding(tar, size)
                    setMode(target, mode, defaultMode = 0x1A4)
                }
                '3', '4', '6' -> {
                    // Device nodes / FIFOs are not used by the rootfs; skip payload.
                    skipData(tar, size)
                }
                else -> {
                    // Unknown extension entry; ignore payload safely.
                    skipData(tar, size)
                }
            }
        }

        for ((target, linkTarget) in pendingHardlinks) {
            if (isCancelled()) throw CancellationException("解压已取消")
            ensureParents(root, target)
            Files.deleteIfExists(target)
            try {
                Files.createLink(target, linkTarget)
            } catch (_: Exception) {
                if (Files.isRegularFile(linkTarget, LinkOption.NOFOLLOW_LINKS)) {
                    Files.copy(linkTarget, target)
                } else {
                    throw IOException("无法创建硬链接: $target")
                }
            }
        }
    }

    private fun readBlock(input: InputStream): ByteArray? {
        val block = ByteArray(BLOCK)
        var offset = 0
        while (offset < BLOCK) {
            val read = input.read(block, offset, BLOCK - offset)
            if (read < 0) {
                if (offset == 0) return null
                throw EOFException("归档数据不完整")
            }
            offset += read
        }
        return block
    }

    private fun readData(input: InputStream, size: Long): ByteArray {
        if (size < 0 || size > 4L * 1024 * 1024) throw IOException("PAX 扩展头过大")
        val data = ByteArray(size.toInt())
        var offset = 0
        while (offset < data.size) {
            val read = input.read(data, offset, data.size - offset)
            if (read < 0) throw EOFException("归档数据不完整")
            offset += read
        }
        return data
    }

    private fun copyExact(
        input: InputStream,
        output: FileOutputStream,
        size: Long,
        buffer: ByteArray,
        isCancelled: () -> Boolean,
    ) {
        var remaining = size
        while (remaining > 0) {
            if (isCancelled()) throw CancellationException("解压已取消")
            val toRead = minOf(buffer.size.toLong(), remaining).toInt()
            val read = input.read(buffer, 0, toRead)
            if (read < 0) throw EOFException("归档文件数据不完整")
            output.write(buffer, 0, read)
            remaining -= read
        }
    }

    private fun skipData(input: InputStream, size: Long) {
        skipExactly(input, size)
        skipPadding(input, size)
    }

    private fun skipPadding(input: InputStream, size: Long) {
        val padding = ((BLOCK - (size % BLOCK)) % BLOCK).toInt()
        skipExactly(input, padding.toLong())
    }

    private fun skipExactly(input: InputStream, count: Long) {
        var remaining = count
        val scratch = ByteArray(8192)
        while (remaining > 0) {
            val read = input.read(scratch, 0, minOf(scratch.size.toLong(), remaining).toInt())
            if (read < 0) throw EOFException("归档数据不完整")
            remaining -= read
        }
    }

    private fun parseString(block: ByteArray, offset: Int, length: Int): String {
        var end = offset
        val limit = minOf(block.size, offset + length)
        while (end < limit && block[end] != 0.toByte()) end++
        return String(block, offset, end - offset, Charsets.UTF_8)
    }

    private fun parseMode(block: ByteArray, offset: Int, length: Int): Int {
        val value = parseOctal(block, offset, length)
        return value.toInt() and 0x1FF
    }

    private fun parseSize(block: ByteArray, offset: Int, length: Int): Long {
        val first = block[offset].toInt().and(0xFF)
        if (first and 0x80 != 0) {
            // GNU base-256 encoding.
            var value = 0L
            for (index in 1 until length) {
                value = (value shl 8) or block[offset + index].toLong().and(0xFF)
            }
            return value
        }
        return parseOctal(block, offset, length)
    }

    private fun parseOctal(block: ByteArray, offset: Int, length: Int): Long {
        var index = offset
        val end = minOf(block.size, offset + length)
        while (index < end && (block[index] == 0.toByte() || block[index] == ' '.code.toByte())) index++
        var value = 0L
        var digits = 0
        while (index < end) {
            val ch = block[index].toInt().toChar()
            if (ch in '0'..'7') {
                value = (value shl 3) + (ch - '0')
                digits++
                index++
            } else {
                break
            }
        }
        if (digits == 0) return 0
        return value
    }

    private fun parsePax(data: ByteArray): HashMap<String, String> {
        val result = HashMap<String, String>()
        var index = 0
        while (index < data.size) {
            var space = index
            while (space < data.size && data[space] != ' '.code.toByte()) space++
            if (space >= data.size) break
            val length = String(data, index, space - index, Charsets.US_ASCII).toIntOrNull() ?: break
            if (length <= 0 || index + length > data.size) break
            val end = index + length
            var contentStart = space + 1
            val contentEnd = if (data[end - 1] == '\n'.code.toByte()) end - 1 else end
            if (contentEnd >= contentStart) {
                var separator = contentStart
                while (separator < contentEnd && data[separator] != '='.code.toByte()) separator++
                if (separator < contentEnd) {
                    val key = String(data, contentStart, separator - contentStart, Charsets.UTF_8)
                    val value = String(data, separator + 1, contentEnd - separator - 1, Charsets.UTF_8)
                    result[key] = value
                }
            }
            index = end
        }
        return result
    }

    /** Returns null for the archive root entry itself; rejects unsafe paths. */
    internal fun resolveTarget(root: Path, rawName: String): Path? {
        val name = rawName.replace('\\', '/')
        if (name.startsWith("/")) throw IOException("拒绝绝对路径归档条目: $rawName")
        val segments = name.split('/').filter { it.isNotEmpty() && it != "." }
        if (segments.isEmpty()) return null
        if (segments.any { it == ".." }) throw IOException("拒绝包含 .. 的归档条目: $rawName")
        var current = root
        for (segment in segments) {
            current = current.resolve(segment)
        }
        val normalized = current.normalize()
        if (!normalized.startsWith(root.normalize())) {
            throw IOException("归档条目路径越界: $rawName")
        }
        return normalized
    }

    private fun ensureParents(root: Path, target: Path) {
        val relative = root.relativize(target)
        var current = root
        for (index in 0 until relative.nameCount - 1) {
            current = current.resolve(relative.getName(index))
            if (Files.isSymbolicLink(current)) {
                throw IOException("归档条目经过符号链接目录: $current")
            }
            if (Files.exists(current, LinkOption.NOFOLLOW_LINKS) && !Files.isDirectory(current, LinkOption.NOFOLLOW_LINKS)) {
                throw IOException("归档条目父路径不是目录: $current")
            }
            if (!Files.exists(current, LinkOption.NOFOLLOW_LINKS)) {
                Files.createDirectory(current)
            }
        }
    }

    private fun setMode(path: Path, mode: Int, defaultMode: Int) {
        val effective = if (mode == 0) defaultMode else mode
        val permissions = HashSet<PosixFilePermission>()
        if (effective and 0x100 != 0) permissions.add(PosixFilePermission.OWNER_READ)
        if (effective and 0x80 != 0) permissions.add(PosixFilePermission.OWNER_WRITE)
        if (effective and 0x40 != 0) permissions.add(PosixFilePermission.OWNER_EXECUTE)
        if (effective and 0x20 != 0) permissions.add(PosixFilePermission.GROUP_READ)
        if (effective and 0x10 != 0) permissions.add(PosixFilePermission.GROUP_WRITE)
        if (effective and 0x8 != 0) permissions.add(PosixFilePermission.GROUP_EXECUTE)
        if (effective and 0x4 != 0) permissions.add(PosixFilePermission.OTHERS_READ)
        if (effective and 0x2 != 0) permissions.add(PosixFilePermission.OTHERS_WRITE)
        if (effective and 0x1 != 0) permissions.add(PosixFilePermission.OTHERS_EXECUTE)
        try {
            Files.setPosixFilePermissions(path, permissions)
        } catch (_: Exception) {
            val file = path.toFile()
            file.setReadable(effective and 0x4 != 0, false)
            file.setWritable(effective and 0x2 != 0, false)
            file.setExecutable(effective and 0x1 != 0, false)
        }
    }

    private fun deleteRecursively(path: Path) {
        if (Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) {
            Files.list(path).use { stream ->
                stream.forEach { deleteRecursively(it) }
            }
        }
        Files.deleteIfExists(path)
    }
}
