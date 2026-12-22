package com.rommarcade.app

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInstaller
import android.os.Build
import androidx.core.content.ContextCompat
import androidx.core.content.IntentCompat
import app.tauri.plugin.Invoke
import java.io.File
import kotlin.concurrent.thread

/**
 * Installs an APK: RomMArcade's own update, or an emulator on a TV, which has
 * no web browser to download one with. Android checks that the APK is the app
 * asked for and that its key follows from an installed copy's; an update of
 * RomMArcade closes the app to replace it. Android asks the player first,
 * except where Android 12 and later let an app that installed itself before
 * update itself without asking.
 */
object AppInstall {
    private const val ACTION = "com.rommarcade.app.INSTALL_RESULT"

    fun install(activity: Activity, apk: File, name: String, invoke: Invoke) {
        val own = name == activity.packageName
        // Copying the APK takes long enough to freeze the page.
        thread(name = "app-install") {
            val installer = activity.packageManager.packageInstaller
            var id = -1
            var receiver: BroadcastReceiver? = null
            try {
                val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
                params.setAppPackageName(name)
                params.setSize(apk.length())
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
                }
                id = installer.createSession(params)
                installer.openSession(id).use { session ->
                    session.openWrite("base.apk", 0, apk.length()).use { out ->
                        apk.inputStream().use { it.copyTo(out) }
                        session.fsync(out)
                    }
                    receiver = listen(activity, id, own, invoke)
                    // Android fills in the result, so the intent is mutable;
                    // it names this app, so nobody else receives it.
                    val mutable = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0
                    val answer = PendingIntent.getBroadcast(
                        activity,
                        id,
                        Intent(ACTION).setPackage(activity.packageName),
                        PendingIntent.FLAG_UPDATE_CURRENT or mutable,
                    )
                    session.commit(answer.intentSender)
                }
            } catch (error: Exception) {
                receiver?.let { activity.applicationContext.unregisterReceiver(it) }
                if (id != -1) runCatching { installer.abandonSession(id) }
                invoke.reject("Android could not take the ${if (own) "update" else "app"}: ${error.message ?: error}")
            }
        }
    }

    private fun listen(activity: Activity, id: Int, own: Boolean, invoke: Invoke): BroadcastReceiver {
        val what = if (own) "update" else "app"
        val unchanged = if (own) "so RomMArcade was left unchanged" else "so nothing was installed"
        val context = activity.applicationContext
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(from: Context, intent: Intent) {
                if (intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1) != id) return
                val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
                if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                    val ask = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java)
                    if (ask != null) activity.startActivity(ask)
                    return
                }
                context.unregisterReceiver(this)
                when (status) {
                    PackageInstaller.STATUS_SUCCESS -> invoke.resolve()
                    PackageInstaller.STATUS_FAILURE_ABORTED ->
                        invoke.reject("The install was cancelled, $unchanged.")
                    PackageInstaller.STATUS_FAILURE_CONFLICT, PackageInstaller.STATUS_FAILURE_INCOMPATIBLE ->
                        invoke.reject(
                            if (own) "Android refused the update because it doesn't match the installed copy. Download the APK from the release page."
                            else "Android refused the app because it doesn't fit this device or an installed copy from another source. Uninstall that copy first.",
                        )
                    PackageInstaller.STATUS_FAILURE_STORAGE ->
                        invoke.reject("There isn't enough free space to install the $what. Free some space, then try again.")
                    else -> {
                        val why = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "code $status"
                        invoke.reject("Android refused the $what, $unchanged ($why).")
                    }
                }
            }
        }
        ContextCompat.registerReceiver(context, receiver, IntentFilter(ACTION), ContextCompat.RECEIVER_NOT_EXPORTED)
        return receiver
    }
}
