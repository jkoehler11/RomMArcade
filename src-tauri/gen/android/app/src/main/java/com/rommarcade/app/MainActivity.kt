package com.rommarcade.app

import android.content.Intent
import android.os.Bundle
import android.system.Os
import androidx.activity.enableEdgeToEdge

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    tellEmuLibraryTheInstalledEmulators()
    enableEdgeToEdge()
    super.onCreate(savedInstanceState)
  }

  override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
    super.onActivityResult(requestCode, resultCode, data)
    DolphinMirror.onResult(this, requestCode, resultCode, data)
  }

  /**
   * EmuLibrary finds emulators by package id, and native code cannot ask the
   * package manager. The app can see only the packages its manifest names in
   * <queries>, so this lists exactly the installed emulators, before the Rust
   * core starts.
   */
  private fun tellEmuLibraryTheInstalledEmulators() {
    val packages = try {
      packageManager.getInstalledPackages(0).map { it.packageName }.filter { it != packageName }
    } catch (error: RuntimeException) {
      emptyList()
    }
    Os.setenv("EMULIBRARY_ANDROID_PACKAGES", packages.sorted().joinToString(","), true)
  }
}
