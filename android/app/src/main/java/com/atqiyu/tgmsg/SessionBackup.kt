package com.atqiyu.tgmsg

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.net.Uri
import org.json.JSONException
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.StandardCopyOption
import java.nio.file.attribute.PosixFilePermissions
import java.security.SecureRandom
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.Base64
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

class SessionBackupException(message: String, cause: Throwable? = null) : Exception(message, cause)

data class SessionBackupData(
    val apiId: Long,
    val apiHash: String,
    val sessionName: String,
    val sessionBytes: ByteArray,
    val exportedAt: String,
    val appVersion: String,
)

/**
 * Password-encrypted backup of the Telethon session and API credentials.
 *
 * Binary format: magic | iterations (int) | salt (16) | iv (12) | AES-GCM ciphertext+tag
 */
object SessionBackup {
    const val MAGIC = "TGMSGBK1"
    const val FORMAT = "tgmsg-session-backup"
    const val VERSION = 1
    const val MIN_PASSWORD_LENGTH = 8
    const val FILE_EXTENSION = ".tgmsgbackup"
    const val DEFAULT_ITERATIONS = 210_000
    const val MIN_ITERATIONS = 10_000
    const val MAX_ITERATIONS = 1_000_000

    private const val SALT_LENGTH = 16
    private const val IV_LENGTH = 12
    private const val GCM_TAG_BITS = 128
    private const val MAX_BACKUP_BYTES = 16 * 1024 * 1024
    private val SESSION_NAME_RE = Regex("^[A-Za-z0-9._-]{1,64}$")
    private val SQLITE_HEADER = "SQLite format 3\u0000".toByteArray(Charsets.ISO_8859_1)

    fun encode(
        data: SessionBackupData,
        password: CharArray,
        iterations: Int = DEFAULT_ITERATIONS,
    ): ByteArray {
        if (password.size < MIN_PASSWORD_LENGTH) {
            throw SessionBackupException("密码至少需要 $MIN_PASSWORD_LENGTH 位")
        }
        if (iterations < MIN_ITERATIONS || iterations > MAX_ITERATIONS) {
            throw SessionBackupException("不支持的加密强度")
        }
        val payload = JSONObject().apply {
            put("format", FORMAT)
            put("version", VERSION)
            put("exported_at", data.exportedAt)
            put("app_version", data.appVersion)
            put("api_id", data.apiId)
            put("api_hash", data.apiHash)
            put("session_name", data.sessionName)
            put("session", Base64.getEncoder().encodeToString(data.sessionBytes))
        }.toString().toByteArray(Charsets.UTF_8)

        val random = SecureRandom()
        val salt = ByteArray(SALT_LENGTH).also { random.nextBytes(it) }
        val iv = ByteArray(IV_LENGTH).also { random.nextBytes(it) }
        val key = deriveKey(password, salt, iterations)
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(GCM_TAG_BITS, iv))
            val ciphertext = cipher.doFinal(payload)
            val output = ByteArrayOutputStream()
            DataOutputStream(output).use { stream ->
                stream.write(MAGIC.toByteArray(Charsets.US_ASCII))
                stream.writeInt(iterations)
                stream.write(salt)
                stream.write(iv)
                stream.write(ciphertext)
            }
            return output.toByteArray()
        } finally {
            key.fill(0)
            payload.fill(0)
        }
    }

    fun decode(bytes: ByteArray, password: CharArray): SessionBackupData {
        if (bytes.size < MAGIC.length + 4 + SALT_LENGTH + IV_LENGTH + 16) {
            throw SessionBackupException("备份文件格式无效")
        }
        if (bytes.size > MAX_BACKUP_BYTES) {
            throw SessionBackupException("备份文件过大")
        }
        val input = DataInputStream(ByteArrayInputStream(bytes))
        val magic = ByteArray(MAGIC.length).also { input.readFully(it) }
        if (!magic.contentEquals(MAGIC.toByteArray(Charsets.US_ASCII))) {
            throw SessionBackupException("不是有效的 tgmsg 会话备份文件")
        }
        val iterations = input.readInt()
        if (iterations < MIN_ITERATIONS || iterations > MAX_ITERATIONS) {
            throw SessionBackupException("备份文件的加密参数无效")
        }
        val salt = ByteArray(SALT_LENGTH).also { input.readFully(it) }
        val iv = ByteArray(IV_LENGTH).also { input.readFully(it) }
        val ciphertext = ByteArray(input.available()).also { input.readFully(it) }
        if (ciphertext.size < 16) throw SessionBackupException("备份文件已损坏")

        val key = deriveKey(password, salt, iterations)
        val plain = try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(key, "AES"), GCMParameterSpec(GCM_TAG_BITS, iv))
            cipher.doFinal(ciphertext)
        } catch (_: AEADBadTagException) {
            throw SessionBackupException("密码错误或备份文件已损坏")
        } catch (_: Exception) {
            throw SessionBackupException("密码错误或备份文件已损坏")
        } finally {
            key.fill(0)
        }
        try {
            val json = try {
                JSONObject(String(plain, Charsets.UTF_8))
            } catch (exc: JSONException) {
                throw SessionBackupException("备份文件内容无效", exc)
            }
            if (json.optString("format") != FORMAT || json.optInt("version") != VERSION) {
                throw SessionBackupException("不支持的备份文件版本")
            }
            val apiId = json.optLong("api_id", 0)
            val apiHash = json.optString("api_hash").trim()
            val sessionName = normalizeSessionName(json.optString("session_name"))
            if (apiId <= 0 || apiHash.isEmpty() || apiHash == "your_api_hash_here") {
                throw SessionBackupException("备份文件缺少有效的 API 凭证")
            }
            val sessionB64 = json.optString("session")
            val sessionBytes = try {
                Base64.getDecoder().decode(sessionB64)
            } catch (exc: IllegalArgumentException) {
                throw SessionBackupException("备份中的会话数据无效", exc)
            }
            if (!hasSqliteHeader(sessionBytes)) {
                throw SessionBackupException("备份中的会话文件格式无效")
            }
            return SessionBackupData(
                apiId = apiId,
                apiHash = apiHash,
                sessionName = sessionName,
                sessionBytes = sessionBytes,
                exportedAt = json.optString("exported_at"),
                appVersion = json.optString("app_version"),
            )
        } finally {
            plain.fill(0)
        }
    }

    fun buildBackupData(dirs: AppPaths, appVersion: String): SessionBackupData {
        val config = readConfig(dirs.data)
        val apiId = config["api_id"]?.trim()?.toLongOrNull()
            ?: throw SessionBackupException("尚未配置 API 凭证，请先完成 Telegram 登录")
        if (apiId <= 0) throw SessionBackupException("API ID 无效，请检查配置")
        val apiHash = config["api_hash"]?.trim().orEmpty()
        if (apiHash.isEmpty() || apiHash == "your_api_hash_here") {
            throw SessionBackupException("尚未配置 API Hash，请先完成 Telegram 登录")
        }
        val sessionName = normalizeSessionName(config["session"])
        val sessionFile = resolveSessionFile(dirs.data, sessionName)
        if (!sessionFile.isFile) {
            throw SessionBackupException("尚未登录：找不到会话文件，请先完成 Telegram 登录")
        }
        val bytes = snapshotSession(sessionFile)
        return SessionBackupData(
            apiId = apiId,
            apiHash = apiHash,
            sessionName = sessionName,
            sessionBytes = bytes,
            exportedAt = OffsetDateTime.now().format(DateTimeFormatter.ISO_OFFSET_DATE_TIME),
            appVersion = appVersion,
        )
    }

    fun exportToUri(
        context: Context,
        dirs: AppPaths,
        uri: Uri,
        password: CharArray,
        appVersion: String,
    ) {
        val backup = buildBackupData(dirs, appVersion)
        val encrypted = encode(backup, password)
        val resolver = context.contentResolver
        val stream = resolver.openOutputStream(uri, "w")
            ?: throw SessionBackupException("无法写入备份文件")
        stream.use { it.write(encrypted) }
    }

    fun decodeFromUri(context: Context, uri: Uri, password: CharArray): SessionBackupData {
        val resolver = context.contentResolver
        val bytes = resolver.openInputStream(uri)?.use { stream ->
            val out = ByteArrayOutputStream()
            val buffer = ByteArray(64 * 1024)
            var total = 0
            while (true) {
                val read = stream.read(buffer)
                if (read < 0) break
                total += read
                if (total > MAX_BACKUP_BYTES) throw SessionBackupException("备份文件过大")
                out.write(buffer, 0, read)
            }
            out.toByteArray()
        } ?: throw SessionBackupException("无法读取备份文件")
        return decode(bytes, password)
    }

    /** Applies a decrypted backup to data/, preserving unrelated config settings. */
    fun importBackup(dirs: AppPaths, backup: SessionBackupData) {
        if (backup.apiId <= 0 || backup.apiHash.isBlank()) {
            throw SessionBackupException("备份凭据无效")
        }
        if (!hasSqliteHeader(backup.sessionBytes)) {
            throw SessionBackupException("备份中的会话文件格式无效")
        }
        val dataDir = dirs.data
        if (!dataDir.exists() && !dataDir.mkdirs()) {
            throw IOException("无法创建数据目录")
        }
        val sessionName = normalizeSessionName(backup.sessionName)
        val target = resolveSessionFile(dataDir, sessionName)
        val temp = File(dataDir, "${target.name}.importing")
        FileOutputStream(temp).use { output ->
            output.write(backup.sessionBytes)
            output.flush()
            output.fd.sync()
        }
        try {
            Files.setPosixFilePermissions(temp.toPath(), PosixFilePermissions.fromString("rw-------"))
        } catch (_: Exception) {
            // Best effort on file systems without POSIX permissions.
        }
        moveReplace(temp.toPath(), target.toPath())
        for (suffix in listOf("-journal", "-wal", "-shm")) {
            File(target.absolutePath + suffix).delete()
        }
        val escapedHash = backup.apiHash.replace("\\", "\\\\").replace("\"", "\\\"")
        updateConfig(
            dataDir,
            linkedMapOf(
                "api_id" to backup.apiId.toString(),
                "api_hash" to "\"$escapedHash\"",
                "session" to sessionName,
            ),
        )
    }

    internal fun normalizeSessionName(raw: String?): String {
        var name = raw?.trim().orEmpty().trim('"', '\'')
        if (name.isEmpty()) name = "tgmsg"
        if (name.endsWith(".session")) name = name.removeSuffix(".session")
        if (!SESSION_NAME_RE.matches(name) || name.contains("..") || name.startsWith(".")) {
            throw SessionBackupException("会话名称无效")
        }
        return name
    }

    internal fun resolveSessionFile(dataDir: File, sessionName: String): File {
        val normalized = normalizeSessionName(sessionName)
        val file = File(dataDir, "$normalized.session")
        val rootPath = dataDir.canonicalFile
        val filePath = file.canonicalFile
        if (filePath.parentFile != rootPath) {
            throw SessionBackupException("会话路径越界")
        }
        return file
    }

    internal fun readConfig(dataDir: File): Map<String, String> {
        val configFile = File(dataDir, "config.yaml")
        if (!configFile.isFile) return emptyMap()
        val result = LinkedHashMap<String, String>()
        for (rawLine in configFile.readLines(Charsets.UTF_8)) {
            val line = rawLine.trim()
            if (line.isEmpty() || line.startsWith("#")) continue
            val colon = line.indexOf(':')
            if (colon <= 0) continue
            val key = line.substring(0, colon).trim()
            var value = line.substring(colon + 1).trim()
            if (value.length >= 2 &&
                ((value.startsWith("\"") && value.endsWith("\"")) ||
                    (value.startsWith("'") && value.endsWith("'")))
            ) {
                value = value.substring(1, value.length - 1)
            }
            result[key] = value
        }
        return result
    }

    private fun updateConfig(dataDir: File, updates: Map<String, String>) {
        val configFile = File(dataDir, "config.yaml")
        val lines = if (configFile.isFile) {
            configFile.readLines(Charsets.UTF_8).toMutableList()
        } else {
            mutableListOf(
                "# tg-msg-downloader 配置文件（Android）",
                "output_dir: \"output\"",
                "comments_limit: 100",
                "proxy: \"\"",
                "connections: 8",
            )
        }
        val remaining = updates.keys.toMutableSet()
        for (index in lines.indices) {
            val trimmed = lines[index].trimStart()
            if (trimmed.startsWith("#")) continue
            val key = trimmed.substringBefore(':').trim()
            if (key in remaining) {
                lines[index] = "$key: ${updates[key]}"
                remaining.remove(key)
            }
        }
        for (key in updates.keys) {
            if (key in remaining) lines.add("$key: ${updates[key]}")
        }
        val temp = File(dataDir, "config.yaml.tmp")
        temp.writeText(lines.joinToString("\n", postfix = "\n"), Charsets.UTF_8)
        moveReplace(temp.toPath(), configFile.toPath())
    }

    private fun moveReplace(source: Path, target: Path) {
        try {
            Files.move(
                source,
                target,
                StandardCopyOption.REPLACE_EXISTING,
                StandardCopyOption.ATOMIC_MOVE,
            )
        } catch (_: AtomicMoveNotSupportedException) {
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING)
        }
    }

    private fun snapshotSession(sessionFile: File): ByteArray {
        try {
            val db = SQLiteDatabase.openDatabase(
                sessionFile.absolutePath,
                null,
                SQLiteDatabase.OPEN_READWRITE,
            )
            try {
                try {
                    db.rawQuery("PRAGMA wal_checkpoint(FULL)", null).use { it.moveToFirst() }
                } catch (_: Exception) {
                    // Rollback-journal databases do not need a WAL checkpoint.
                }
                db.rawQuery("PRAGMA integrity_check", null).use { cursor ->
                    if (!cursor.moveToFirst() || cursor.getString(0) != "ok") {
                        throw SessionBackupException("会话数据库完整性校验失败")
                    }
                }
            } finally {
                db.close()
            }
        } catch (exc: SessionBackupException) {
            throw exc
        } catch (exc: Exception) {
            AppLogger.w("SessionBackup", "SQLite checkpoint failed, copying file as-is", exc)
        }
        val bytes = sessionFile.readBytes()
        if (!hasSqliteHeader(bytes)) {
            throw SessionBackupException("会话文件格式无效")
        }
        return bytes
    }

    private fun hasSqliteHeader(bytes: ByteArray): Boolean {
        if (bytes.size < SQLITE_HEADER.size) return false
        for (index in SQLITE_HEADER.indices) {
            if (bytes[index] != SQLITE_HEADER[index]) return false
        }
        return true
    }

    private fun deriveKey(password: CharArray, salt: ByteArray, iterations: Int): ByteArray {
        val spec = PBEKeySpec(password, salt, iterations, 256)
        try {
            return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                .generateSecret(spec)
                .encoded
        } finally {
            spec.clearPassword()
        }
    }
}
