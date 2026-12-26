package com.lodatracker.phone

import android.app.AlarmManager
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** What mobile.py asks of Android. */
@Suppress("unused") // called from Python
class Native(private val app: Context) {
    fun browser() = HiddenBrowser(app)
    fun forgetSession() = HiddenBrowser.forget()

    /** Encrypts the Loda login and the Neon login with a key that never leaves the phone. */
    fun crypt(encrypt: Boolean, raw: ByteArray): ByteArray {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        if (encrypt) {
            cipher.init(Cipher.ENCRYPT_MODE, key())
            return cipher.iv + cipher.doFinal(raw)
        }
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
        return cipher.doFinal(raw, 12, raw.size - 12)
    }

    private fun key(): SecretKey {
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keys.getKey("secrets", null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder("secrets", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }

    fun plan(at: Long) = Background.plan(app, at)
    fun checkEnded() = Widgets.ended(app)

    fun drawWidgets(json: String) = Widgets.show(app, json)

    fun openLink(url: String) = app.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))

    fun share(text: String) = app.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain")
        .putExtra(Intent.EXTRA_TEXT, text), null).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))

    /** Asks the home screen to add a widget. False if it can't do that. */
    fun addWidget(n: Int): Boolean {
        val manager = app.getSystemService(AppWidgetManager::class.java)
        return manager.isRequestPinAppWidgetSupported && manager.requestPinAppWidget(ComponentName(app, Widgets.ALL[n].first), null, null)
    }

    fun about() = "${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE}"

    /** Puts a file in Downloads. */
    fun saveFile(name: String, data: ByteArray) {
        if (Build.VERSION.SDK_INT >= 29) {
            val at = app.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "application/zip")
            })!!
            app.contentResolver.openOutputStream(at)!!.use { it.write(data) }
        } else { // before Android 10 the shared folder needs a permission; the app's own one doesn't
            File(app.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), name).writeBytes(data)
        }
    }
}
