package com.atqiyu.tgmsg

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.MatrixCursor
import android.net.Uri
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.DocumentsProvider
import android.provider.DocumentsContract.Document
import android.provider.DocumentsContract.Root
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.nio.file.FileAlreadyExistsException

/**
 * Exposes the app-private container data directory (mounted as
 * /mnt/tgmsg-data inside proot) through the Storage Access Framework.
 *
 * The data stays in internal storage; system file managers (and SAF-aware
 * tools such as MT Manager) discover it as the "TGMsg 容器存储" document root.
 */
class ContainerDocumentsProvider : DocumentsProvider() {
    private lateinit var dataDir: File

    override fun onCreate(): Boolean {
        val ctx = context ?: return false
        dataDir = AppPaths(ctx.filesDir).data
        if (!dataDir.exists()) dataDir.mkdirs()
        return true
    }

    override fun queryRoots(projection: Array<out String>?): Cursor {
        val columns = projection ?: DEFAULT_ROOT_COLUMNS
        val cursor = MatrixCursor(columns)
        val row = cursor.newRow()
        val root = resolveRoot()
        val values = mapOf(
            Root.COLUMN_ROOT_ID to ROOT_ID,
            Root.COLUMN_DOCUMENT_ID to ContainerDocumentPaths.ROOT_ID,
            Root.COLUMN_TITLE to ROOT_TITLE,
            Root.COLUMN_SUMMARY to ROOT_SUMMARY,
            Root.COLUMN_FLAGS to (
                Root.FLAG_SUPPORTS_CREATE or
                    Root.FLAG_SUPPORTS_SEARCH or
                    Root.FLAG_SUPPORTS_IS_CHILD
                ),
            Root.COLUMN_ICON to R.drawable.ic_folder,
            Root.COLUMN_AVAILABLE_BYTES to root.usableSpace,
            Root.COLUMN_CAPACITY_BYTES to root.totalSpace,
            Root.COLUMN_MIME_TYPES to "*/*",
        )
        for (column in columns) row.add(values[column])
        return cursor
    }

    override fun queryDocument(documentId: String, projection: Array<out String>?): Cursor {
        val file = resolveOrThrow(documentId)
        val columns = projection ?: DEFAULT_DOCUMENT_COLUMNS
        val cursor = MatrixCursor(columns)
        addDocumentRow(cursor, columns, documentId, file)
        return cursor
    }

    override fun queryChildDocuments(
        parentDocumentId: String,
        projection: Array<out String>?,
        sortOrder: String?,
    ): Cursor {
        val parent = resolveOrThrow(parentDocumentId)
        val columns = projection ?: DEFAULT_DOCUMENT_COLUMNS
        val cursor = MatrixCursor(columns)
        if (!parent.isDirectory) return cursor
        val children = parent.listFiles()
            ?.filterNot { it.name == ".tgmsg-web.lock" }
            ?.sortedWith(
                compareBy<File>({ !it.isDirectory }, { it.name.lowercase() }),
            )
            ?: emptyList()
        for (child in children) {
            val id = ContainerDocumentPaths.documentIdFor(dataDir, child) ?: continue
            addDocumentRow(cursor, columns, id, child)
        }
        return cursor
    }

    override fun querySearchDocuments(
        rootId: String,
        query: String,
        projection: Array<out String>?,
    ): Cursor {
        val columns = projection ?: DEFAULT_DOCUMENT_COLUMNS
        val cursor = MatrixCursor(columns)
        if (rootId != ContainerDocumentPaths.ROOT_ID) return cursor
        val needle = query.trim().lowercase()
        if (needle.isEmpty()) return cursor
        val root = resolveRoot()
        val stack = ArrayDeque<File>()
        stack.add(root)
        var visited = 0
        val maxResults = 250
        val maxVisited = 5000
        while (stack.isNotEmpty() && visited < maxVisited && cursor.count < maxResults) {
            val current = stack.removeLast()
            val children = current.listFiles() ?: continue
            for (child in children) {
                visited++
                if (visited >= maxVisited) break
                if (child.name == ".tgmsg-web.lock") continue
                if (child.name.lowercase().contains(needle)) {
                    val id = ContainerDocumentPaths.documentIdFor(dataDir, child) ?: continue
                    addDocumentRow(cursor, columns, id, child)
                    if (cursor.count >= maxResults) break
                }
                if (child.isDirectory) stack.add(child)
            }
        }
        return cursor
    }

    override fun getDocumentType(documentId: String): String {
        val file = resolveOrThrow(documentId)
        return mimeType(file)
    }

    override fun openDocument(
        documentId: String,
        mode: String,
        signal: CancellationSignal?,
    ): ParcelFileDescriptor {
        val file = resolveOrThrow(documentId)
        if (file.isDirectory) throw FileNotFoundException("无法打开目录")
        return try {
            ParcelFileDescriptor.open(file, ParcelFileDescriptor.parseMode(mode))
        } catch (exc: Exception) {
            throw FileNotFoundException(exc.message ?: "无法打开文件")
        }
    }

    override fun createDocument(
        parentDocumentId: String,
        mimeType: String,
        displayName: String,
    ): String {
        val parent = resolveOrThrow(parentDocumentId)
        if (!parent.isDirectory) throw FileNotFoundException("父目录不存在")
        if (!ContainerDocumentPaths.isValidDisplayName(displayName)) {
            throw IllegalArgumentException("文件名无效")
        }
        val target = File(parent, displayName.trim())
        if (target.exists()) throw FileAlreadyExistsException(target.absolutePath)
        val created = try {
            if (mimeType == Document.MIME_TYPE_DIR) {
                target.mkdirs()
            } else {
                target.createNewFile()
            }
        } catch (exc: IOException) {
            throw IOException(exc.message ?: "无法创建文件", exc)
        }
        if (!created) throw IOException("无法创建文件: $displayName")
        return ContainerDocumentPaths.documentIdFor(dataDir, target)
            ?: throw IOException("无法创建文件: $displayName")
    }

    override fun deleteDocument(documentId: String) {
        if (documentId == ContainerDocumentPaths.ROOT_ID) {
            throw FileNotFoundException("不能删除根目录")
        }
        val file = resolveOrThrow(documentId)
        val deleted = if (file.isDirectory) file.deleteRecursively() else file.delete()
        if (!deleted) throw FileNotFoundException("无法删除文件")
    }

    override fun removeDocument(parentDocumentId: String, documentId: String) {
        deleteDocument(documentId)
    }

    override fun renameDocument(documentId: String, displayName: String): String? {
        if (documentId == ContainerDocumentPaths.ROOT_ID) {
            throw FileNotFoundException("不能重命名根目录")
        }
        val file = resolveOrThrow(documentId)
        if (!ContainerDocumentPaths.isValidDisplayName(displayName)) {
            throw IllegalArgumentException("文件名无效")
        }
        val parent = file.parentFile ?: throw FileNotFoundException("父目录不存在")
        val target = File(parent, displayName.trim())
        if (target.exists() && target.canonicalFile != file.canonicalFile) {
            throw FileAlreadyExistsException(target.absolutePath)
        }
        if (file.canonicalFile == target.canonicalFile) {
            return ContainerDocumentPaths.documentIdFor(dataDir, file)
        }
        if (!file.renameTo(target)) throw IOException("无法重命名文件")
        return ContainerDocumentPaths.documentIdFor(dataDir, target)
    }

    override fun isChildDocument(parentDocumentId: String, documentDocumentId: String): Boolean {
        val parent = ContainerDocumentPaths.resolve(dataDir, parentDocumentId) ?: return false
        val child = ContainerDocumentPaths.resolve(dataDir, documentDocumentId) ?: return false
        if (parent == child) return false
        return try {
            val parentPath = parent.canonicalFile.path
            val childPath = child.canonicalFile.path
            childPath.startsWith(parentPath + File.separator)
        } catch (_: Exception) {
            false
        }
    }

    private fun resolveRoot(): File {
        if (!dataDir.exists()) dataDir.mkdirs()
        return dataDir
    }

    private fun resolveOrThrow(documentId: String): File {
        val file = ContainerDocumentPaths.resolve(resolveRoot(), documentId)
            ?: throw FileNotFoundException("文件不存在")
        if (!file.exists()) throw FileNotFoundException("文件不存在")
        return file
    }

    private fun addDocumentRow(
        cursor: MatrixCursor,
        columns: Array<out String>,
        documentId: String,
        file: File,
    ) {
        val isRoot = documentId == ContainerDocumentPaths.ROOT_ID
        val isDir = file.isDirectory
        val flags = when {
            isRoot -> Document.FLAG_DIR_SUPPORTS_CREATE
            isDir -> Document.FLAG_DIR_SUPPORTS_CREATE or
                Document.FLAG_SUPPORTS_DELETE or
                Document.FLAG_SUPPORTS_RENAME
            else -> Document.FLAG_SUPPORTS_WRITE or
                Document.FLAG_SUPPORTS_DELETE or
                Document.FLAG_SUPPORTS_RENAME
        }
        val values = mapOf(
            Document.COLUMN_DOCUMENT_ID to documentId,
            Document.COLUMN_DISPLAY_NAME to if (isRoot) ROOT_TITLE else file.name,
            Document.COLUMN_MIME_TYPE to mimeType(file),
            Document.COLUMN_FLAGS to flags,
            Document.COLUMN_SIZE to if (isDir) null else file.length(),
            Document.COLUMN_LAST_MODIFIED to if (isRoot) null else file.lastModified(),
            Document.COLUMN_ICON to if (isRoot) R.drawable.ic_folder else null,
        )
        val row = cursor.newRow()
        for (column in columns) row.add(values[column])
    }

    private fun mimeType(file: File): String {
        if (file.isDirectory) return Document.MIME_TYPE_DIR
        return FileNames.mimeTypeForName(file.name)
    }

    companion object {
        private const val ROOT_ID = "container"
        private const val ROOT_TITLE = "TGMsg 容器存储"
        private const val ROOT_SUMMARY = "应用私有存储 /mnt/tgmsg-data（配置、会话、输出与记录）"

        fun authority(context: Context): String = "${context.packageName}.documents"

        fun rootDocumentUri(context: Context): Uri =
            DocumentsContract.buildDocumentUri(authority(context), ContainerDocumentPaths.ROOT_ID)

        private val DEFAULT_ROOT_COLUMNS = arrayOf(
            Root.COLUMN_ROOT_ID,
            Root.COLUMN_DOCUMENT_ID,
            Root.COLUMN_TITLE,
            Root.COLUMN_SUMMARY,
            Root.COLUMN_FLAGS,
            Root.COLUMN_ICON,
            Root.COLUMN_AVAILABLE_BYTES,
            Root.COLUMN_CAPACITY_BYTES,
            Root.COLUMN_MIME_TYPES,
        )

        private val DEFAULT_DOCUMENT_COLUMNS = arrayOf(
            Document.COLUMN_DOCUMENT_ID,
            Document.COLUMN_DISPLAY_NAME,
            Document.COLUMN_MIME_TYPE,
            Document.COLUMN_FLAGS,
            Document.COLUMN_SIZE,
            Document.COLUMN_LAST_MODIFIED,
            Document.COLUMN_ICON,
        )
    }
}
