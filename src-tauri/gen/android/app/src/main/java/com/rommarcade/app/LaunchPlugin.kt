package com.rommarcade.app

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ComponentName
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.Settings
import app.tauri.PermissionState
import app.tauri.annotation.Command
import app.tauri.annotation.Permission
import app.tauri.annotation.PermissionCallback
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import java.io.File

/**
 * What the Rust core cannot do from its own process on Android: start another
 * app's activity, and send the player to the "All files access" setting that
 * lets the games folder sit where emulators can read it.
 */
@TauriPlugin(
    permissions = [Permission(strings = ["android.permission.ACCESS_LOCAL_NETWORK"], alias = "localNetwork")],
)
class LaunchPlugin(private val activity: Activity) : Plugin(activity) {

    /** Starts the intent EmuLibrary's launch plan describes. */
    @Command
    fun startIntent(invoke: Invoke) {
        val spec = invoke.getArgs()
        try {
            val intent = Intent()
            val component = spec.optString("component")
            if (component.isNotEmpty()) ComponentName.unflattenFromString(component)?.let { intent.component = it }
            else intent.setPackage(spec.optString("package"))
            spec.optString("action").takeIf { it.isNotEmpty() && it != "null" }?.let { intent.action = it }
            val uris = mutableListOf<Uri>()
            spec.optString("data").takeIf { it.isNotEmpty() && it != "null" }?.let {
                val uri = Uri.parse(it)
                intent.data = uri
                if (uri.scheme == "content") uris.add(uri)
            }
            spec.optJSONArray("categories")?.let { list ->
                for (i in 0 until list.length()) intent.addCategory(list.getString(i))
            }
            spec.optJSONObject("extras")?.let { extras ->
                for (key in extras.keys()) {
                    val value = extras.getString(key)
                    intent.putExtra(key, value)
                    if (value.startsWith("content://")) uris.add(Uri.parse(value))
                }
            }
            spec.optJSONObject("extras_bool")?.let { extras ->
                for (key in extras.keys()) intent.putExtra(key, extras.getBoolean(key))
            }
            spec.optJSONObject("extras_array")?.let { extras ->
                for (key in extras.keys()) {
                    val list = extras.getJSONArray(key)
                    intent.putExtra(key, Array(list.length()) { list.getString(it) })
                }
            }
            var flags = Intent.FLAG_ACTIVITY_NEW_TASK
            spec.optJSONArray("flags")?.let { list ->
                for (i in 0 until list.length()) {
                    flags = flags or when (list.getString(i)) {
                        "ACTIVITY_CLEAR_TASK" -> Intent.FLAG_ACTIVITY_CLEAR_TASK
                        "ACTIVITY_CLEAR_TOP" -> Intent.FLAG_ACTIVITY_CLEAR_TOP
                        "ACTIVITY_NO_HISTORY" -> Intent.FLAG_ACTIVITY_NO_HISTORY
                        else -> 0
                    }
                }
            }
            // A game handed over as a content:// link is ours to share: the
            // emulator may read (and, for its saves beside it, write) it.
            if (uris.isNotEmpty()) {
                flags = flags or Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                val clip = ClipData.newRawUri("game", uris[0])
                for (uri in uris.drop(1)) clip.addItem(ClipData.Item(uri))
                intent.clipData = clip
            }
            intent.flags = flags
            activity.startActivity(intent)
            invoke.resolve()
        } catch (error: ActivityNotFoundException) {
            invoke.reject("The emulator is not installed, or it has no ${spec.optString("component")} screen.")
        } catch (error: Exception) {
            invoke.reject(error.message ?: error.toString())
        }
    }

    /**
     * The add-on modules another app has installed. RetroArch's Play Store
     * build installs each core as one, named after the core.
     */
    @Command
    fun installedModules(invoke: Invoke) {
        val name = invoke.getArgs().optString("package")
        val out = JSObject()
        try {
            val info = activity.packageManager.getApplicationInfo(name, 0)
            val modules = app.tauri.plugin.JSArray()
            info.splitNames?.forEach { modules.put(it) }
            out.put("installed", true)
            out.put("modules", modules)
        } catch (error: Exception) {
            out.put("installed", false)
        }
        invoke.resolve(out)
    }

    /** Opens another app at its own start screen. */
    @Command
    fun openApp(invoke: Invoke) {
        val name = invoke.getArgs().optString("package")
        val intent = activity.packageManager.getLaunchIntentForPackage(name)
        if (intent == null) {
            invoke.reject("$name is not installed.")
            return
        }
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        activity.startActivity(intent)
        invoke.resolve()
    }

    /** Open a web page or store listing in the browser/Play Store. */
    @Command
    fun openUrl(invoke: Invoke) {
        val web = invoke.getArgs().optString("url")
        if (!web.startsWith("https://") && !web.startsWith("http://")) {
            invoke.reject("Only web links can be opened.")
            return
        }
        try {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(web))
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            activity.startActivity(intent)
            invoke.resolve()
        } catch (error: ActivityNotFoundException) {
            invoke.reject("No browser or store is installed to open $web.")
        }
    }

    /** Whether RomMArcade may use shared storage outside its own folders. */
    @Command
    fun storageAccess(invoke: Invoke) {
        val granted = Build.VERSION.SDK_INT < Build.VERSION_CODES.R || Environment.isExternalStorageManager()
        invoke.resolve(JSObject().put("granted", granted))
    }

    /** Whether Dolphin's save folder has been connected through the picker. */
    @Command
    fun dolphinStatus(invoke: Invoke) {
        invoke.resolve(DolphinMirror.status(activity))
    }

    /** Opens the system picker so the player can grant Dolphin's save folder. */
    @Command
    fun connectDolphin(invoke: Invoke) {
        DolphinMirror.connect(activity, invoke)
    }

    /** Copies Dolphin's saves into the mirror EmuLibrary scans. */
    @Command
    fun dolphinPull(invoke: Invoke) {
        DolphinMirror.pull(activity, invoke)
    }

    /** Copies RomMArcade changed saves back into Dolphin's folder. */
    @Command
    fun dolphinPush(invoke: Invoke) {
        DolphinMirror.push(activity, invoke)
    }

    /** Reads Dolphin's Config/Dolphin.ini through the connected folder. */
    @Command
    fun dolphinConfigRead(invoke: Invoke) {
        DolphinMirror.readConfig(activity, invoke)
    }

    /** Writes Dolphin's Config/Dolphin.ini through the connected folder. */
    @Command
    fun dolphinConfigWrite(invoke: Invoke) {
        DolphinMirror.writeConfig(activity, invoke)
    }

    /** Opens the system page where the player turns on "All files access". */
    @Command
    fun askStorageAccess(invoke: Invoke) {
        try {
            val intent = Intent(
                Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                Uri.parse("package:${activity.packageName}"),
            )
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            activity.startActivity(intent)
        } catch (error: Exception) {
            activity.startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        invoke.resolve()
    }

    /**
     * Whether RomMArcade may install its own update. Android asks the player
     * for that once per app; without it, the page to allow it opens.
     */
    @Command
    fun mayInstall(invoke: Invoke) {
        val allowed = Build.VERSION.SDK_INT < Build.VERSION_CODES.O || activity.packageManager.canRequestPackageInstalls()
        if (!allowed) {
            try {
                activity.startActivity(
                    Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}"))
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                )
            } catch (error: ActivityNotFoundException) {
                invoke.reject("This device has no setting to let RomMArcade install updates. Download the APK from the release page.")
                return
            }
        }
        invoke.resolve(JSObject().put("allowed", allowed))
    }

    /**
     * Whether RomMArcade may reach devices on the player's own network, which
     * Android 17 keeps behind a permission. `ask` shows Android's question.
     */
    @Command
    fun localNetwork(invoke: Invoke) {
        val granted = localNetworkGranted()
        if (granted || !invoke.getArgs().optBoolean("ask")) {
            invoke.resolve(JSObject().put("granted", granted))
        } else {
            requestPermissionForAlias("localNetwork", invoke, "localNetworkAnswered")
        }
    }

    @PermissionCallback
    fun localNetworkAnswered(invoke: Invoke) {
        invoke.resolve(JSObject().put("granted", localNetworkGranted()))
    }

    private fun localNetworkGranted(): Boolean =
        Build.VERSION.SDK_INT < 37 || getPermissionState("localNetwork") == PermissionState.GRANTED

    /** Replaces RomMArcade with a newer APK through Android's package installer. */
    @Command
    fun installApk(invoke: Invoke) {
        AppUpdate.install(activity, File(invoke.getArgs().optString("path")), invoke)
    }
}
