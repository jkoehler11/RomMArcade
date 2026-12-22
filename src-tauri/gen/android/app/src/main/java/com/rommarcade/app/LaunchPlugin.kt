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
import android.view.inputmethod.InputMethodManager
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
    permissions = [
        Permission(strings = ["android.permission.ACCESS_LOCAL_NETWORK"], alias = "localNetwork"),
        // Android 10 and older, which has no "All files access".
        Permission(strings = ["android.permission.WRITE_EXTERNAL_STORAGE"], alias = "storage"),
    ],
)
class LaunchPlugin(private val activity: Activity) : Plugin(activity) {
    /** The game RetroArch was last started with from here. */
    private var lastRetroArch = ""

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
            // The same game once more is a way back to it: RetroArch, left with
            // Home, goes on where it was. Another game needs it started afresh.
            val game = "$component ${spec.optJSONObject("extras")}"
            if (component.startsWith("com.retroarch") && game == lastRetroArch) {
                flags = flags and Intent.FLAG_ACTIVITY_CLEAR_TASK.inv()
            }
            intent.flags = flags
            activity.startActivity(intent)
            if (component.startsWith("com.retroarch")) lastRetroArch = game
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

    /** The emulators installed right now, for one installed while the app runs. */
    @Command
    fun installedEmulators(invoke: Invoke) {
        val packages = app.tauri.plugin.JSArray()
        Device.installedEmulators(activity).forEach { packages.put(it) }
        invoke.resolve(JSObject().put("packages", packages))
    }

    /** Opens the TV's keyboard for the text field that has the focus in the page. */
    @Command
    fun showKeyboard(invoke: Invoke) {
        activity.runOnUiThread {
            activity.currentFocus?.let { page ->
                activity.getSystemService(InputMethodManager::class.java)?.showSoftInput(page, 0)
            }
            invoke.resolve()
        }
    }

    /** Puts the app away and shows the TV's home screen, as Back does there. */
    @Command
    fun leaveApp(invoke: Invoke) {
        activity.moveTaskToBack(true)
        invoke.resolve()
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
        invoke.resolve(JSObject().put("granted", storageGranted()))
    }

    private fun storageGranted(): Boolean =
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) getPermissionState("storage") == PermissionState.GRANTED
        else Environment.isExternalStorageManager()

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

    /**
     * Opens the system page where the player turns on "All files access".
     * Android 10 and older asks with a dialog instead. Android 11 and 12 on a
     * TV have no such page at all: `opened` is then false.
     */
    @Command
    fun askStorageAccess(invoke: Invoke) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            requestPermissionForAlias("storage", invoke, "storageAnswered")
            return
        }
        val pages = listOf(
            Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:${activity.packageName}")),
            Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION),
        )
        val opened = pages.any { page ->
            runCatching { activity.startActivity(page.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isSuccess
        }
        invoke.resolve(JSObject().put("opened", opened))
    }

    @PermissionCallback
    fun storageAnswered(invoke: Invoke) {
        invoke.resolve(JSObject().put("opened", true))
    }

    /**
     * Whether RomMArcade may install apps: its own update, or an emulator on a
     * TV. Android asks the player for that once per app; without it, the page
     * to allow it opens.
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
                invoke.reject("This device has no setting to let RomMArcade install apps.")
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

    /**
     * Installs an APK through Android's package installer: a newer RomMArcade,
     * or the emulator `package` names.
     */
    @Command
    fun installApk(invoke: Invoke) {
        val args = invoke.getArgs()
        val name = args.optString("package").ifEmpty { activity.packageName }
        AppInstall.install(activity, File(args.optString("path")), name, invoke)
    }
}
