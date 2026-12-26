package com.lodatracker.phone

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Handler
import android.os.Looper
import android.view.View
import android.webkit.CookieManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.ServiceWorkerClient
import android.webkit.ServiceWorkerController
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ExecutionException
import java.util.concurrent.TimeUnit
import kotlin.math.roundToInt

/** Loda's page in a WebView that is never on the screen. The page is 412 x 915 on every phone, whatever its
    screen or text size, as on the PC. The Loda script decides everything; this only loads, runs and draws. */
class HiddenBrowser(private val app: Context) {
    private var web: WebView? = null
    private val width = (412 * app.resources.displayMetrics.density).roundToInt()
    private val height = (915 * app.resources.displayMetrics.density).roundToInt()

    @SuppressLint("SetJavaScriptEnabled")
    fun open(script: String) = onMain<Boolean>(20) { r ->
        check(WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) { "Android System WebView is too old. Update it in the Play Store." }
        val w = WebView(app)
        web = w
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            textZoom = 100
            allowFileAccess = false
            allowContentAccess = false
            setGeolocationEnabled(false)
        }
        w.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest) = refuse(request)
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                web = null // the check stops with an error; the app itself goes on
                view.destroy()
                return true
            }
        }
        ServiceWorkerController.getInstance().setServiceWorkerClient(object : ServiceWorkerClient() {
            override fun shouldInterceptRequest(request: WebResourceRequest) = refuse(request)
        })
        WebViewCompat.addDocumentStartJavaScript(w, script, setOf("*"))
        w.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY))
        w.layout(0, 0, width, height)
        r.complete(true)
    }

    fun load(url: String) = onMain<Boolean>(10) { r -> page().loadUrl(url); r.complete(true) }

    fun eval(script: String, seconds: Int): String = onMain(seconds.toLong()) { r -> page().evaluateJavascript(script) { r.complete(it ?: "null") } }

    /** A small JPEG of the page as it is now. The script covers the login fields just before this, so it waits
        until that is really drawn: without that answer there is no picture. */
    fun picture(): ByteArray = onMain(5) { r ->
        page().postVisualStateCallback(0, object : WebView.VisualStateCallback() {
            override fun onComplete(id: Long) {
                try {
                    val b = Bitmap.createBitmap(412, 915, Bitmap.Config.RGB_565)
                    Canvas(b).apply { scale(412f / width, 915f / height) }.let { page().draw(it) }
                    r.complete(ByteArrayOutputStream().also { b.compress(Bitmap.CompressFormat.JPEG, 60, it) }.toByteArray())
                } catch (e: Throwable) {
                    r.completeExceptionally(e)
                }
            }
        })
    }

    fun close() = onMain<Boolean>(10) { r -> web?.destroy(); web = null; CookieManager.getInstance().flush(); r.complete(true) }

    private fun page() = checkNotNull(web) { "the hidden browser ended by itself" }

    companion object {
        private val main = Handler(Looper.getMainLooper())

        /** Only Loda's own servers can be reached: no ads, maps, chat or tracking of others. */
        private fun refuse(request: WebResourceRequest): WebResourceResponse? {
            val host = request.url.host ?: return null
            if (host == "loda.com.kh" || host.endsWith(".loda.com.kh")) return null
            if (BuildConfig.DEBUG && host == "10.0.2.2") return null // the made-up site on the PC, for tests
            return WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), ByteArrayInputStream(ByteArray(0)))
        }

        private fun <T> onMain(seconds: Long, work: (CompletableFuture<T>) -> Unit): T {
            val r = CompletableFuture<T>()
            main.post { try { work(r) } catch (e: Throwable) { r.completeExceptionally(e) } }
            try { return r.get(seconds, TimeUnit.SECONDS) } catch (e: ExecutionException) { throw e.cause ?: e }
        }

        /** Another login, or none: Loda must not stay signed in as before. */
        fun forget() {
            onMain<Boolean>(10) { r ->
                WebStorage.getInstance().deleteAllData()
                CookieManager.getInstance().removeAllCookies { r.complete(true) }
            }
        }
    }
}
