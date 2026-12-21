package com.rommarcade.app

import android.content.Intent
import android.content.pm.PackageManager
import android.database.Cursor
import android.database.MatrixCursor
import android.net.Uri
import android.os.Binder
import android.os.CancellationSignal
import android.os.Environment
import android.os.ParcelFileDescriptor
import android.os.Process
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import android.provider.DocumentsProvider
import java.io.File
import java.io.FileNotFoundException

/**
 * A read-only DocumentsProvider over the shared RomMArcade folder.
 *
 * Flycast resolves Android game URIs through DocumentsContract; a
 * FileProvider URI is not a document URI and makes it fail with "Invalid
 * URI".  This provider gives Flycast a document URI it understands while
 * exposing nothing outside /storage/emulated/0/RomMArcade and only to a
 * caller holding a URI grant from RomMArcade.
 */
class RomMStorageProvider : DocumentsProvider() {
    companion object {
        const val AUTHORITY = "com.rommarcade.app.documents"
        private const val ROOT_ID = "rommarcade"
        private const val ROOT_FOLDER = "RomMArcade"
        private val DEFAULT_COLUMNS = arrayOf(
            Document.COLUMN_DOCUMENT_ID,
            Document.COLUMN_DISPLAY_NAME,
            Document.COLUMN_MIME_TYPE,
            Document.COLUMN_FLAGS,
            Document.COLUMN_SIZE,
            Document.COLUMN_LAST_MODIFIED,
        )
    }

    override fun onCreate(): Boolean = true

    private fun sharedRoot(): File =
        Environment.getExternalStorageDirectory().canonicalFile

    private fun fileFor(documentId: String): File {
        val root = sharedRoot()
        val relative = if (documentId == ROOT_ID) ROOT_FOLDER else documentId
        val file = File(root, relative).canonicalFile
        if (file != root && !file.path.startsWith(root.path + File.separator)) {
            throw FileNotFoundException(documentId)
        }
        return file
    }

    private fun documentIdFor(file: File): String {
        val root = sharedRoot()
        if (file == root) return ROOT_FOLDER
        return file.relativeTo(root).path.replace(File.separatorChar, '/')
    }

    /** The caller must be RomMArcade itself or hold a URI grant for this document. */
    private fun enforceRead(documentId: String) {
        if (Binder.getCallingUid() == Process.myUid()) return
        val uri = DocumentsContract.buildDocumentUri(AUTHORITY, documentId)
        if (context?.checkCallingOrSelfUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            != PackageManager.PERMISSION_GRANTED
        ) {
            throw SecurityException("No grant to read $uri")
        }
    }

    private fun valuesFor(file: File, documentId: String): Map<String, Any?> = mapOf(
        Document.COLUMN_DOCUMENT_ID to documentId,
        Document.COLUMN_DISPLAY_NAME to if (documentId == ROOT_ID) ROOT_FOLDER else file.name,
        Document.COLUMN_MIME_TYPE to
            if (file.isDirectory) Document.MIME_TYPE_DIR else "application/octet-stream",
        Document.COLUMN_FLAGS to 0,
        Document.COLUMN_SIZE to if (file.isDirectory) null else file.length(),
        Document.COLUMN_LAST_MODIFIED to file.lastModified(),
    )

    private fun cursorFor(columns: Array<out String>?, file: File, documentId: String): Cursor {
        val cols = columns ?: DEFAULT_COLUMNS
        val values = valuesFor(file, documentId)
        val cursor = MatrixCursor(cols)
        cursor.addRow(cols.map { values[it] }.toTypedArray())
        return cursor
    }

    override fun queryRoots(projection: Array<out String>?): Cursor {
        val cols = projection ?: arrayOf(
            DocumentsContract.Root.COLUMN_ROOT_ID,
            DocumentsContract.Root.COLUMN_DOCUMENT_ID,
            DocumentsContract.Root.COLUMN_TITLE,
            DocumentsContract.Root.COLUMN_FLAGS,
            DocumentsContract.Root.COLUMN_ICON,
        )
        val values = mapOf(
            DocumentsContract.Root.COLUMN_ROOT_ID to ROOT_ID,
            DocumentsContract.Root.COLUMN_DOCUMENT_ID to ROOT_ID,
            DocumentsContract.Root.COLUMN_TITLE to "RomMArcade",
            DocumentsContract.Root.COLUMN_FLAGS to 0,
            DocumentsContract.Root.COLUMN_ICON to null,
        )
        val cursor = MatrixCursor(cols)
        cursor.addRow(cols.map { values[it] }.toTypedArray())
        return cursor
    }

    override fun queryDocument(documentId: String, projection: Array<out String>?): Cursor {
        enforceRead(documentId)
        val file = fileFor(documentId)
        if (!file.exists()) throw FileNotFoundException(documentId)
        return cursorFor(projection, file, documentId)
    }

    override fun queryChildDocuments(
        parentDocumentId: String,
        projection: Array<out String>?,
        sortOrder: String?,
    ): Cursor {
        enforceRead(parentDocumentId)
        val parent = fileFor(parentDocumentId)
        if (!parent.isDirectory) throw FileNotFoundException(parentDocumentId)
        val cols = projection ?: DEFAULT_COLUMNS
        val cursor = MatrixCursor(cols)
        parent.listFiles()?.sortedBy { it.name }?.forEach { child ->
            val id = documentIdFor(child)
            val values = valuesFor(child, id)
            cursor.addRow(cols.map { values[it] }.toTypedArray())
        }
        return cursor
    }

    override fun openDocument(
        documentId: String,
        mode: String,
        signal: CancellationSignal?,
    ): ParcelFileDescriptor {
        enforceRead(documentId)
        val file = fileFor(documentId)
        if (!file.isFile) throw FileNotFoundException(documentId)
        val flags = when (mode) {
            "r" -> ParcelFileDescriptor.MODE_READ_ONLY
            "rw" -> ParcelFileDescriptor.MODE_READ_WRITE
            else -> throw FileNotFoundException("RomMArcade games are read-only")
        }
        return ParcelFileDescriptor.open(file, flags)
    }

    override fun isChildDocument(parentDocumentId: String, documentId: String): Boolean {
        val parent = if (parentDocumentId == ROOT_ID) ROOT_FOLDER else parentDocumentId
        return documentId.startsWith(parent.trimEnd('/') + "/") || documentId == parent
    }

    override fun findDocumentPath(
        parentDocumentId: String?,
        childDocumentId: String,
    ): DocumentsContract.Path {
        enforceRead(childDocumentId)
        // Flycast only asks this for playlists; a single image does not need
        // it.  One entry makes its parent lookup return empty instead of
        // throwing on a URI that is not a tree.
        return DocumentsContract.Path(ROOT_ID, listOf(childDocumentId))
    }
}
