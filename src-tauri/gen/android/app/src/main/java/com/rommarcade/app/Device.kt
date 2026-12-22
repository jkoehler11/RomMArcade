package com.rommarcade.app

import android.app.UiModeManager
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration

/** What the app asks about the device it runs on. */
object Device {
    /** A TV or a TV box: played from the couch with a remote, no touch screen. */
    fun isTv(context: Context): Boolean {
        val mode = context.getSystemService(UiModeManager::class.java)?.currentModeType
        return mode == Configuration.UI_MODE_TYPE_TELEVISION ||
            context.packageManager.hasSystemFeature(PackageManager.FEATURE_LEANBACK)
    }

    /** The installed emulators: Android shows the app only the ones its manifest names. */
    fun installedEmulators(context: Context): List<String> = try {
        context.packageManager.getInstalledPackages(0)
            .map { it.packageName }
            .filter { it != context.packageName }
            .sorted()
    } catch (error: RuntimeException) {
        emptyList()
    }
}
