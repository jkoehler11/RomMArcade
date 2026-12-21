package com.rommarcade.app

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Environment
import android.provider.DocumentsContract
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import java.io.File
import java.io.IOException

/**
 * Dolphin keeps its user folder in Android/data/org.dolphinemu.dolphinemu,
 * which Android 11+ hides from other apps even with All files access.
 * Dolphin's own DocumentsProvider exposes that folder through the system file
 * picker, so the player grants RomMArcade a tree once; this copies the folders
 * that hold saves and states into a mirror the native library can scan at
 * Android/media/com.rommarcade.app/dolphin-emu.  Writes made by RomMArcade go
 * back through the same grant.
 */
object DolphinMirror {
    private const val AUTHORITY = "org.dolphinemu.dolphinemu.user"
    private const val REQUEST_TREE = 0x0d0f
    private const val PREFS = "dolphin_saves"
    private const val KEY_TREE = "tree_uri"
    private const val MIME_DIR = DocumentsContract.Document.MIME_TYPE_DIR

    private class Stats {
        var pulled = 0
        var pushed = 0
        var skipped = 0
    }

    private data class FileInfo(val docId: String, val size: Long, val mtime: Long)

    private class ProviderIndex(private val context: Context, private val tree: Uri) {
        val dirs = HashMap<String, String>()
        val files = HashMap<String, FileInfo>()

        init {
            val root = DocumentsContract.getTreeDocumentId(tree)
            dirs[""] = root
            scan(context, tree, root, "")
        }

        private fun scan(ctx: Context, tree: Uri, docId: String, path: String) {
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, docId)
            val cursor = ctx.contentResolver.query(children, null, null, null, null)
                ?: throw IOException("Dolphin did not list its save folder.")
            cursor.use {
                val idAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
                val nameAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
                val mimeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_MIME_TYPE)
                val sizeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_SIZE)
                val timeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                while (it.moveToNext()) {
                    val childId = it.getString(idAt) ?: continue
                    val name = it.getString(nameAt) ?: continue
                    val mime = it.getString(mimeAt) ?: ""
                    val rel = if (path.isEmpty()) name else "$path/$name"
                    if (mime == MIME_DIR) {
                        if (wantedDir(rel)) {
                            dirs[rel] = childId
                            scan(ctx, tree, childId, rel)
                        }
                    } else if (wantedFile(rel)) {
                        val size = if (it.isNull(sizeAt)) 0L else it.getLong(sizeAt)
                        val mtime = if (it.isNull(timeAt)) 0L else it.getLong(timeAt)
                        files[rel] = FileInfo(childId, size, mtime)
                    }
                }
            }
        }

        fun ensureDir(relative: String): String {
            if (relative.isEmpty()) return dirs[""]!!
            dirs[relative]?.let { return it }
            val cut = relative.lastIndexOf('/')
            val parentRel = if (cut >= 0) relative.substring(0, cut) else ""
            val name = if (cut >= 0) relative.substring(cut + 1) else relative
            val parentId = ensureDir(parentRel)
            val parentUri = DocumentsContract.buildDocumentUriUsingTree(tree, parentId)
            val created = DocumentsContract.createDocument(
                context.contentResolver, parentUri, MIME_DIR, name,
            ) ?: throw IOException("Dolphin would not make the folder $relative.")
            val id = documentId(created)
            dirs[relative] = id
            return id
        }
    }

    @Volatile
    private var waiting: Invoke? = null

    private fun prefs(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun storedUri(context: Context): Uri? {
        val saved = prefs(context).getString(KEY_TREE, null) ?: return null
        val uri = Uri.parse(saved)
        val held = context.contentResolver.persistedUriPermissions.any {
            it.uri == uri && it.isReadPermission
        }
        return if (held) uri else null
    }

    private fun mirrorDir(context: Context): File =
        File(Environment.getExternalStorageDirectory(), "Android/media/${context.packageName}/dolphin-emu")

    private fun wantedDir(path: String): Boolean =
        path == "GC" || path.startsWith("GC/") ||
            path == "StateSaves" || path.startsWith("StateSaves/") ||
            path == "Wii" || path == "Wii/title" || path.startsWith("Wii/title/")

    private fun wantedFile(path: String): Boolean =
        path.startsWith("GC/") || path.startsWith("StateSaves/") || path.startsWith("Wii/title/")

    private fun documentId(uri: Uri): String {
        val parts = uri.pathSegments ?: emptyList()
        val at = parts.indexOf("document")
        if (at >= 0 && at + 1 < parts.size) return parts[at + 1]
        return DocumentsContract.getDocumentId(uri)
    }

    private fun pullDir(
        ctx: Context,
        tree: Uri,
        docId: String,
        path: String,
        mirror: File,
        stats: Stats,
    ) {
        val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, docId)
        val cursor = ctx.contentResolver.query(children, null, null, null, null)
            ?: throw IOException("Dolphin did not list its save folder.")
        cursor.use {
            val idAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
            val nameAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
            val mimeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_MIME_TYPE)
            val sizeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_SIZE)
            val timeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
            while (it.moveToNext()) {
                val childId = it.getString(idAt) ?: continue
                val name = it.getString(nameAt) ?: continue
                val mime = it.getString(mimeAt) ?: ""
                val rel = if (path.isEmpty()) name else "$path/$name"
                if (mime == MIME_DIR) {
                    if (wantedDir(rel)) {
                        File(mirror, rel).mkdirs()
                        pullDir(ctx, tree, childId, rel, mirror, stats)
                    }
                } else if (wantedFile(rel)) {
                    val size = if (it.isNull(sizeAt)) 0L else it.getLong(sizeAt)
                    val mtime = if (it.isNull(timeAt)) 0L else it.getLong(timeAt)
                    pullFile(ctx, tree, childId, rel, size, mtime, mirror, stats)
                }
            }
        }
    }

    private fun pullFile(
        ctx: Context,
        tree: Uri,
        docId: String,
        relative: String,
        size: Long,
        mtime: Long,
        mirror: File,
        stats: Stats,
    ) {
        val dest = File(mirror, relative)
        if (dest.isFile) {
            val localTime = dest.lastModified()
            // A newer mirror file is a save RomMArcade wrote and has not pushed yet.
            if (mtime > 0L && localTime > mtime) {
                stats.skipped++
                return
            }
            if (localTime == mtime && dest.length() == size) {
                stats.skipped++
                return
            }
            if (mtime <= 0L && dest.length() == size) {
                stats.skipped++
                return
            }
        }
        dest.parentFile?.mkdirs()
        val temp = File(dest.parentFile, ".${dest.name}.rommarcade-pull")
        val docUri = DocumentsContract.buildDocumentUriUsingTree(tree, docId)
        val input = ctx.contentResolver.openInputStream(docUri)
            ?: throw IOException("Could not read $relative from Dolphin.")
        input.use { source ->
            temp.outputStream().use { target -> source.copyTo(target) }
        }
        if (size > 0L && temp.length() != size) {
            temp.delete()
            throw IOException("Dolphin's $relative changed while it was being copied.")
        }
        if (mtime > 0L) temp.setLastModified(mtime)
        if (dest.exists()) {
            if (dest.isDirectory) dest.deleteRecursively() else dest.delete()
        }
        if (!temp.renameTo(dest)) {
            temp.copyTo(dest, overwrite = true)
            temp.delete()
        }
        stats.pulled++
    }

    private fun pullTree(context: Context, tree: Uri): JSObject {
        val stats = Stats()
        val mirror = mirrorDir(context)
        mirror.mkdirs()
        val root = DocumentsContract.getTreeDocumentId(tree)
        pullDir(context, tree, root, "", mirror, stats)
        val out = JSObject()
        out.put("pulled", stats.pulled)
        out.put("skipped", stats.skipped)
        out.put("mirror", mirror.absolutePath)
        return out
    }

    private fun documentStamp(ctx: Context, tree: Uri, docId: String): Pair<Long, Long>? {
        val uri = DocumentsContract.buildDocumentUriUsingTree(tree, docId)
        // No projection: Dolphin's provider always adds its default columns
        // (document id, name, mime type, size, last modified, flags).
        val cursor = ctx.contentResolver.query(uri, null, null, null, null) ?: return null
        cursor.use {
            if (!it.moveToFirst()) return null
            val sizeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_SIZE)
            val timeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
            val size = if (it.isNull(sizeAt)) 0L else it.getLong(sizeAt)
            val mtime = if (it.isNull(timeAt)) 0L else it.getLong(timeAt)
            return Pair(size, mtime)
        }
    }

    private fun pushFile(
        ctx: Context,
        tree: Uri,
        index: ProviderIndex,
        relative: String,
        local: File,
        stats: Stats,
    ) {
        val cut = relative.lastIndexOf('/')
        val parentRel = if (cut >= 0) relative.substring(0, cut) else ""
        val name = if (cut >= 0) relative.substring(cut + 1) else relative
        val size = local.length()
        val mtime = local.lastModified()
        val existing = index.files[relative]
        val docId: String
        if (existing != null) {
            if (mtime <= existing.mtime && size == existing.size) {
                stats.skipped++
                return
            }
            docId = existing.docId
        } else {
            val parentId = index.ensureDir(parentRel)
            val parentUri = DocumentsContract.buildDocumentUriUsingTree(tree, parentId)
            val created = DocumentsContract.createDocument(
                ctx.contentResolver, parentUri, "application/octet-stream", name,
            ) ?: throw IOException("Dolphin would not make $relative.")
            docId = documentId(created)
        }
        val uri = DocumentsContract.buildDocumentUriUsingTree(tree, docId)
        val output = ctx.contentResolver.openOutputStream(uri, "wt")
            ?: throw IOException("Could not write $relative into Dolphin.")
        output.use { target ->
            local.inputStream().use { source -> source.copyTo(target) }
        }
        val stamp = documentStamp(ctx, tree, docId)
        if (stamp != null) {
            index.files[relative] = FileInfo(docId, stamp.first, stamp.second)
            if (stamp.second > 0L) local.setLastModified(stamp.second)
        }
        stats.pushed++
    }

    private fun pushTree(context: Context, tree: Uri): JSObject {
        val stats = Stats()
        val mirror = mirrorDir(context)
        val index = ProviderIndex(context, tree)
        for (folder in listOf("GC", "StateSaves", "Wii/title")) {
            val base = File(mirror, folder)
            if (!base.isDirectory) continue
            base.walkTopDown().filter { it.isFile && !it.name.startsWith(".") }.forEach { local ->
                val relative = local.relativeTo(mirror).path.replace(File.separatorChar, '/')
                if (wantedFile(relative)) {
                    pushFile(context, tree, index, relative, local, stats)
                }
            }
        }
        val out = JSObject()
        out.put("pushed", stats.pushed)
        out.put("skipped", stats.skipped)
        out.put("mirror", mirror.absolutePath)
        return out
    }

    /** A direct child of [parentId] with this display name, if Dolphin has it. */
    private fun findChild(
        ctx: Context,
        tree: Uri,
        parentId: String,
        name: String,
        directory: Boolean,
    ): String? {
        val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId)
        val cursor = ctx.contentResolver.query(children, null, null, null, null) ?: return null
        cursor.use {
            val idAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
            val nameAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
            val mimeAt = it.getColumnIndexOrThrow(DocumentsContract.Document.COLUMN_MIME_TYPE)
            while (it.moveToNext()) {
                val childId = it.getString(idAt) ?: continue
                val childName = it.getString(nameAt) ?: continue
                val mime = it.getString(mimeAt) ?: ""
                if (childName == name && (mime == MIME_DIR) == directory) return childId
            }
        }
        return null
    }

    /** Config/Dolphin.ini under Dolphin's user folder; created when [create]. */
    private fun configDocument(ctx: Context, tree: Uri, create: Boolean): String? {
        val root = DocumentsContract.getTreeDocumentId(tree)
        var configId = findChild(ctx, tree, root, "Config", true)
        if (configId == null) {
            if (!create) return null
            val made = DocumentsContract.createDocument(
                ctx.contentResolver,
                DocumentsContract.buildDocumentUriUsingTree(tree, root),
                MIME_DIR,
                "Config",
            ) ?: throw IOException("Dolphin would not make its Config folder.")
            configId = documentId(made)
        }
        var fileId = findChild(ctx, tree, configId, "Dolphin.ini", false)
        if (fileId == null) {
            if (!create) return null
            val made = DocumentsContract.createDocument(
                ctx.contentResolver,
                DocumentsContract.buildDocumentUriUsingTree(tree, configId),
                "application/octet-stream",
                "Dolphin.ini",
            ) ?: throw IOException("Dolphin would not make Config/Dolphin.ini.")
            fileId = documentId(made)
        }
        return fileId
    }

    /** Read Dolphin.ini so the Rust side can merge first-run settings. */
    fun readConfig(activity: Activity, invoke: Invoke) {
        runIo(activity, invoke) { ctx, tree ->
            val out = JSObject()
            val id = configDocument(ctx, tree, create = false)
            if (id == null) {
                out.put("exists", false)
                out.put("text", "")
                return@runIo out
            }
            val uri = DocumentsContract.buildDocumentUriUsingTree(tree, id)
            val text = ctx.contentResolver.openInputStream(uri)
                ?.use { it.readBytes().toString(Charsets.UTF_8) }
                ?: throw IOException("Could not read Dolphin.ini from Dolphin.")
            out.put("exists", true)
            out.put("text", text)
            return@runIo out
        }
    }

    /** Replace Dolphin.ini with the merged first-run settings. */
    fun writeConfig(activity: Activity, invoke: Invoke) {
        val text = invoke.getArgs().optString("text")
        runIo(activity, invoke) { ctx, tree ->
            val id = configDocument(ctx, tree, create = true)
                ?: throw IOException("Dolphin has no Config folder to write.")
            val uri = DocumentsContract.buildDocumentUriUsingTree(tree, id)
            val output = ctx.contentResolver.openOutputStream(uri, "wt")
                ?: throw IOException("Could not write Dolphin.ini in Dolphin.")
            output.use { it.write(text.toByteArray(Charsets.UTF_8)) }
            JSObject().put("written", true)
        }
    }

    private fun runIo(activity: Activity, invoke: Invoke, work: (Context, Uri) -> JSObject) {
        val uri = storedUri(activity)
        if (uri == null) {
            invoke.resolve(JSObject().put("connected", false))
            return
        }
        Thread {
            try {
                val out = work(activity.applicationContext, uri)
                out.put("connected", true)
                activity.runOnUiThread { invoke.resolve(out) }
            } catch (error: Exception) {
                activity.runOnUiThread { invoke.reject(error.message ?: error.toString()) }
            }
        }.start()
    }

    fun status(context: Context): JSObject {
        val installed = try {
            context.packageManager.resolveContentProvider(AUTHORITY, 0) != null
        } catch (_: RuntimeException) {
            false
        }
        val uri = storedUri(context)
        return JSObject()
            .put("supported", installed)
            .put("connected", uri != null)
            .put("mirror", mirrorDir(context).absolutePath)
    }

    fun connect(activity: Activity, invoke: Invoke) {
        val installed = try {
            activity.packageManager.resolveContentProvider(AUTHORITY, 0) != null
        } catch (_: RuntimeException) {
            false
        }
        if (!installed) {
            invoke.reject("Dolphin is not installed, or this version does not share its save folder.")
            return
        }
        waiting = invoke
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
        intent.addFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION or
                Intent.FLAG_GRANT_WRITE_URI_PERMISSION or
                Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION,
        )
        try {
            activity.startActivityForResult(intent, REQUEST_TREE)
        } catch (error: ActivityNotFoundException) {
            waiting = null
            invoke.reject("Android has no file picker to choose Dolphin's folder.")
        }
    }

    @JvmStatic
    fun onResult(activity: Activity, requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != REQUEST_TREE) return
        val invoke = waiting ?: return
        waiting = null
        if (resultCode != Activity.RESULT_OK) {
            invoke.resolve(JSObject().put("connected", false).put("cancelled", true))
            return
        }
        val uri = data?.data
        if (uri == null || uri.authority != AUTHORITY) {
            invoke.reject("Choose Dolphin Emulator in the file picker, not a phone folder.")
            return
        }
        try {
            val want = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            val offered = data?.flags ?: 0
            val take = (offered and want).let { if (it == 0) want else it }
            activity.contentResolver.takePersistableUriPermission(uri, take)
            prefs(activity).edit().putString(KEY_TREE, uri.toString()).apply()
        } catch (error: Exception) {
            invoke.reject("Android did not grant access to Dolphin's folder: ${error.message}")
            return
        }
        Thread {
            try {
                val out = pullTree(activity.applicationContext, uri)
                out.put("connected", true)
                activity.runOnUiThread { invoke.resolve(out) }
            } catch (error: Exception) {
                activity.runOnUiThread { invoke.reject(error.message ?: error.toString()) }
            }
        }.start()
    }

    fun pull(activity: Activity, invoke: Invoke) {
        runIo(activity, invoke) { ctx, uri -> pullTree(ctx, uri) }
    }

    fun push(activity: Activity, invoke: Invoke) {
        runIo(activity, invoke) { ctx, uri -> pushTree(ctx, uri) }
    }
}
