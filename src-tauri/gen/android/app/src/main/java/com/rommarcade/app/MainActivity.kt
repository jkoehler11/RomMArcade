package com.rommarcade.app

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.system.Os
import android.view.KeyEvent
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebView
import androidx.activity.enableEdgeToEdge
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    tellEmuLibraryTheInstalledEmulators()
    tellTheCoreAboutThisDevice()
    enableEdgeToEdge()
    super.onCreate(savedInstanceState)
    if (Device.isTv(this)) keepThePageAboveTheKeyboard()
  }

  private var page: WebView? = null

  override fun onWebViewCreate(webView: WebView) {
    page = webView
    webView.addJavascriptInterface(Bars(), "rommarcadeBars")
    // Android gives no focus to a view that has no size yet.
    if (Device.isTv(this)) webView.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> focusPage() }
  }

  /** The page is drawn under the clock and the gesture bar, and says whether it is light there. */
  private inner class Bars {
    @JavascriptInterface
    fun light(on: Boolean) = runOnUiThread {
      WindowCompat.getInsetsController(window, window.decorView).apply {
        isAppearanceLightStatusBars = on
        isAppearanceLightNavigationBars = on
      }
    }
  }

  /** A game, the settings or the home screen was in front. */
  override fun onWindowFocusChanged(hasFocus: Boolean) {
    super.onWindowFocusChanged(hasFocus)
    if (hasFocus && Device.isTv(this)) focusPage()
  }

  /**
   * Some TVs give the page the focus only at the first arrow key: until then it
   * shows no ring, and OK is lost.
   */
  private fun focusPage() {
    page?.let { view -> view.post { if (!view.hasFocus()) view.requestFocus() } }
  }

  /**
   * The OK key of a remote, as Enter: a page gets no key it knows from
   * DPAD_CENTER, so a text field or a switch would do nothing on OK.
   */
  override fun dispatchKeyEvent(event: KeyEvent): Boolean {
    if (event.keyCode != KeyEvent.KEYCODE_DPAD_CENTER || !Device.isTv(this)) return super.dispatchKeyEvent(event)
    return super.dispatchKeyEvent(
      KeyEvent(
        event.downTime, event.eventTime, event.action, KeyEvent.KEYCODE_ENTER, event.repeatCount,
        event.metaState, event.deviceId, SCAN_ENTER, event.flags, event.source,
      ),
    )
  }

  /**
   * A TV's keyboard takes the lower half of the screen and the page is not told:
   * the page gets the half above it, and scrolls to the field being typed in.
   */
  private fun keepThePageAboveTheKeyboard() {
    val content = findViewById<View>(android.R.id.content)
    ViewCompat.setOnApplyWindowInsetsListener(content) { view, insets ->
      view.setPadding(0, 0, 0, insets.getInsets(WindowInsetsCompat.Type.ime()).bottom)
      insets
    }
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
    Os.setenv("EMULIBRARY_ANDROID_PACKAGES", Device.installedEmulators(this).joinToString(","), true)
  }

  /**
   * Whether this is a TV, its processor and its model: EmuLibrary offers what
   * runs here, and the app opens as an arcade on a TV. A TV's own name ("Living
   * Room TV") is what the phone shows when it links it.
   */
  private fun tellTheCoreAboutThisDevice() {
    val tv = Device.isTv(this)
    Os.setenv("EMULIBRARY_ANDROID_TV", if (tv) "1" else "0", true)
    Os.setenv("EMULIBRARY_ANDROID_ABIS", Build.SUPPORTED_ABIS.joinToString(","), true)
    Os.setenv("EMULIBRARY_ANDROID_MAKER", Build.MANUFACTURER, true)
    Os.setenv("EMULIBRARY_ANDROID_MODEL", Build.MODEL, true)
    Os.setenv("EMULIBRARY_ANDROID_DEVICE", Build.DEVICE, true)
    if (!tv) return
    val name = Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME)
    Os.setenv("HOSTNAME", name?.trim()?.ifEmpty { null } ?: Build.MODEL, true)
  }

  private companion object {
    /** Linux's KEY_ENTER, which the page's `event.code` comes from. */
    const val SCAN_ENTER = 28
  }
}
