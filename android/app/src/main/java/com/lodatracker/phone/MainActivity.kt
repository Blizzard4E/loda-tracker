package com.lodatracker.phone

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.view.View
import android.view.WindowInsets
import android.webkit.JavascriptInterface
import android.webkit.JsResult
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.webkit.WebViewAssetLoader
import org.json.JSONObject
import java.util.concurrent.Executors

/** The PC app's screens, with the layout for phones on top (assets phone.html, phone.css and phone.js). */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var frame: FrameLayout
    private val threads = Executors.newCachedThreadPool()

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        web = WebView(this)
        frame = FrameLayout(this).apply { addView(web) }
        setContentView(frame)
        colours(Widgets.dark(this))
        frame.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val i = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                v.setPadding(i.left, i.top, i.right, i.bottom)
                WindowInsets.CONSUMED
            } else {
                @Suppress("DEPRECATION")
                v.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop, insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
                @Suppress("DEPRECATION") insets.consumeSystemWindowInsets()
            }
        }
        val files = WebViewAssetLoader.Builder().addPathHandler("/", WebViewAssetLoader.AssetsPathHandler(this)).build()
        web.settings.apply { javaScriptEnabled = true; allowFileAccess = false; allowContentAccess = false }
        web.isVerticalScrollBarEnabled = false
        web.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest) = files.shouldInterceptRequest(request.url)
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                startActivity(Intent(Intent.ACTION_VIEW, request.url)) // this page never goes anywhere else
                return true
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onJsAlert(view: WebView, url: String, message: String, result: JsResult) = ask(message, result, false)
            override fun onJsConfirm(view: WebView, url: String, message: String, result: JsResult) = ask(message, result, true)
        }
        web.addJavascriptInterface(Bridge(), "Native")
        val site = if (BuildConfig.DEBUG) intent.getStringExtra("site") else null
        if (site != null) threads.execute { Backend.get(this).callAttr("use_site", site) }
        val database = if (BuildConfig.DEBUG) intent.getStringExtra("database") else null
        if (database != null) threads.execute { Backend.get(this).callAttr("use_database", "10.0.2.2", database) }
        web.loadUrl("https://${WebViewAssetLoader.DEFAULT_DOMAIN}/phone.html")
    }

    private fun ask(message: String, result: JsResult, choice: Boolean): Boolean {
        AlertDialog.Builder(this, if (Widgets.dark(this)) android.R.style.Theme_Material_Dialog_Alert else android.R.style.Theme_Material_Light_Dialog_Alert)
            .setMessage(message).setPositiveButton("OK") { _, _ -> result.confirm() }
            .apply { if (choice) setNegativeButton("Cancel") { _, _ -> result.cancel() } }
            .setOnCancelListener { result.cancel() }.show()
        return true
    }

    private fun colours(dark: Boolean) {
        val paper = Color.parseColor(if (dark) "#151514" else "#f4f3f0")
        frame.setBackgroundColor(paper)
        web.setBackgroundColor(paper)
        @Suppress("DEPRECATION")
        window.apply {
            statusBarColor = paper
            navigationBarColor = paper
            decorView.systemUiVisibility = if (dark) 0 else View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        }
    }

    override fun onResume() { super.onResume(); web.onResume(); web.evaluateJavascript("window.phoneBackInView && phoneBackInView()", null) }
    override fun onPause() { web.onPause(); super.onPause() }
    override fun onDestroy() { web.destroy(); threads.shutdown(); super.onDestroy() }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = web.evaluateJavascript("window.phoneBack ? phoneBack() : false") { if (it != "true") finish() }

    /** window.pywebview.api on the PC. Only our own page is ever loaded, so only it can use this. */
    inner class Bridge {
        @JavascriptInterface
        fun call(id: Int, name: String, args: String) {
            threads.execute {
                val answer = try {
                    "true, " + Backend.get(this@MainActivity).callAttr("call", name, args).toString()
                } catch (e: Throwable) {
                    Log.e("LodaTracker", "$name: ${e.javaClass.simpleName}" + if (BuildConfig.DEBUG) " ${e.message}" else "")
                    "false, " + JSONObject.quote(e.message ?: "error")
                }
                runOnUiThread { if (!isDestroyed) web.evaluateJavascript("phoneAnswer($id, $answer)", null) }
            }
        }

        @JavascriptInterface
        fun theme(dark: Boolean) = runOnUiThread { colours(dark) }
    }
}
