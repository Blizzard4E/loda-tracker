package com.lodatracker.phone

import android.annotation.SuppressLint
import android.app.Presentation
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.os.Handler
import android.os.Looper
import android.util.DisplayMetrics
import android.view.ViewGroup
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

/** Loda's page in a WebView on a screen of its own, which nobody sees. It needs one: without a screen Android hardly
    draws a page, and Loda's login page and tracking panel then never finish closing. That screen also makes the page
    412 x 915 on every phone, whatever the real screen or text size, as on the PC. The Loda script decides
    everything; this only loads, runs and draws. */
class HiddenBrowser(private val app: Context) {
    private var web: WebView? = null
    private var screen: VirtualDisplay? = null
    private var window: Presentation? = null
    private var frames: ImageReader? = null

    @SuppressLint("SetJavaScriptEnabled")
    fun open(script: String) = onMain<Boolean>(20) { r ->
        check(WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) { "Android System WebView is too old. Update it in the Play Store." }
        val drawn = ImageReader.newInstance(WIDTH * SCALE, HEIGHT * SCALE, PixelFormat.RGBA_8888, 3)
        frames = drawn
        drawn.setOnImageAvailableListener({ it.acquireLatestImage()?.close() }, main) // nobody looks at them
        val own = app.getSystemService(DisplayManager::class.java).createVirtualDisplay(
            "Loda check", WIDTH * SCALE, HEIGHT * SCALE, DisplayMetrics.DENSITY_MEDIUM * SCALE, drawn.surface, DisplayManager.VIRTUAL_DISPLAY_FLAG_OWN_CONTENT_ONLY)
        screen = own
        val stage = Presentation(app, own.display)
        window = stage
        val w = WebView(stage.context)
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
        stage.setContentView(w, ViewGroup.LayoutParams(WIDTH * SCALE, HEIGHT * SCALE))
        stage.window?.setLayout(WIDTH * SCALE, HEIGHT * SCALE)
        stage.show()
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
                    val full = Bitmap.createBitmap(WIDTH * SCALE, HEIGHT * SCALE, Bitmap.Config.RGB_565)
                    page().draw(Canvas(full)) // a WebView ignores a smaller scale here, so the picture is made smaller after
                    val b = Bitmap.createScaledBitmap(full, WIDTH, HEIGHT, true)
                    r.complete(ByteArrayOutputStream().also { b.compress(Bitmap.CompressFormat.JPEG, 60, it) }.toByteArray())
                } catch (e: Throwable) {
                    r.completeExceptionally(e)
                }
            }
        })
    }

    fun close() = onMain<Boolean>(10) { r ->
        window?.dismiss(); window = null
        web?.destroy(); web = null
        screen?.release(); screen = null
        frames?.close(); frames = null
        CookieManager.getInstance().flush()
        r.complete(true)
    }

    private fun page() = checkNotNull(web) { "the hidden browser ended by itself" }

    companion object {
        private const val WIDTH = 412
        private const val HEIGHT = 915
        private const val SCALE = 2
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
