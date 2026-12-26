package com.lodatracker.phone

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File

/** The PC app's Python code. Never call this on the main thread: starting takes a moment. */
object Backend {
    private var module: PyObject? = null

    @Synchronized
    fun get(context: Context): PyObject {
        module?.let { return it }
        val app = context.applicationContext
        if (!Python.isStarted()) Python.start(AndroidPlatform(app))
        val m = Python.getInstance().getModule("mobile")
        m.callAttr("start", Native(app), shared(app).path)
        module = m
        return m
    }

    /** The files the PC code opens, copied out of the app once after each update. */
    private fun shared(app: Context): File {
        val dir = File(app.noBackupFilesDir, "shared")
        val stamp = File(dir, "stamp")
        val now = app.packageManager.getPackageInfo(app.packageName, 0).lastUpdateTime.toString()
        if (stamp.exists() && stamp.readText() == now) return dir
        dir.deleteRecursively()
        copy(app, "shared", dir)
        stamp.writeText(now)
        return dir
    }

    private fun copy(app: Context, from: String, to: File) {
        val inside = app.assets.list(from).orEmpty()
        if (inside.isEmpty()) app.assets.open(from).use { i -> to.outputStream().use { i.copyTo(it) } }
        else { to.mkdirs(); inside.forEach { copy(app, "$from/$it", File(to, it)) } }
    }
}
