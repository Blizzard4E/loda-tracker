package com.lodatracker.phone

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.view.View
import android.widget.RemoteViews
import org.json.JSONObject
import java.io.File

/** Dark or light, as chosen in the app. The home screen draws the widgets and only knows the phone's own
    mode, so their colours are always set from here. */
class Look(private val dark: Boolean) {
    val background = if (dark) R.drawable.widget_dark else R.drawable.widget_light
    val ink = Color.parseColor(if (dark) "#ecebe7" else "#1c1b19")
    val soft = Color.parseColor(if (dark) "#a19d95" else "#6b675f")
    val line = Color.parseColor(if (dark) "#31302d" else "#e4e1db")
    fun of(o: JSONObject) = Color.parseColor(o.getString(if (dark) "dark" else "light"))
}

open class StatusWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        Widgets.drawAll(context)
        Background.now(context) // also makes sure the background work is planned
    }
}

class ReadyWidget : StatusWidget()
class ComingWidget : StatusWidget()
class WaitingWidget : StatusWidget()

/** Draws from the last answer of mobile.widgets(), so Python doesn't have to be running. */
object Widgets {
    val ALL = listOf(StatusWidget::class.java to null, ReadyWidget::class.java to "ready", ComingWidget::class.java to "way", WaitingWidget::class.java to "outside")

    private fun file(context: Context) = File(context.noBackupFilesDir, "widgets.json")
    fun data(context: Context): JSONObject? = try { JSONObject(file(context).readText()) } catch (e: Exception) { null }
    /** A check that was asked for on a widget is running. */
    @Volatile var checking = false

    fun ended(context: Context) {
        if (checking) { checking = false; drawAll(context) }
    }

    fun dark(context: Context) = data(context)?.optBoolean("dark", true) ?: true

    @Synchronized
    fun show(context: Context, json: String) {
        val f = file(context)
        if (f.exists() && f.readText() == json) return
        val new = File(f.path + ".new")
        new.writeText(json)
        new.renameTo(f)
        drawAll(context)
    }

    fun drawAll(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        ALL.forEach { (type, group) -> manager.getAppWidgetIds(ComponentName(context, type)).forEach { draw(context, manager, it, group) } }
    }

    private fun draw(context: Context, manager: AppWidgetManager, id: Int, group: String?) {
        val data = data(context)
        val look = Look(data?.optBoolean("dark", true) ?: true)
        val ready = data != null && data.getBoolean("ready")
        val w = when {
            !ready -> message(context, look, "Loda Tracker", "Tap to set up")
            group == null -> status(context, look, data!!.getJSONObject("groups"))
            else -> list(context, look, data!!.getJSONObject("groups").getJSONObject(group), group, id)
        }
        w.setInt(android.R.id.background, "setBackgroundResource", look.background)
        w.setOnClickPendingIntent(android.R.id.background, open(context, PendingIntent.FLAG_IMMUTABLE))
        if (ready) {
            // only after a failed check: then it matters how old this is
            val note = if (checking) "Checking Loda" else data!!.optString("note")
            w.setInt(R.id.refresh, "setColorFilter", look.soft)
            w.setInt(R.id.refresh, "setImageAlpha", if (checking) 90 else 255)
            w.setOnClickPendingIntent(R.id.refresh, PendingIntent.getBroadcast(context, 1,
                Intent(context, Wake::class.java).setAction(Wake.CHECK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            w.setViewVisibility(R.id.note, if (note.isEmpty()) View.GONE else View.VISIBLE)
            w.setTextViewText(R.id.note, note)
            w.setTextColor(R.id.note, look.soft)
        }
        manager.updateAppWidget(id, w)
        if (group != null) @Suppress("DEPRECATION") manager.notifyAppWidgetViewDataChanged(id, R.id.items)
    }

    private fun open(context: Context, flag: Int) = PendingIntent.getActivity(context, flag,
        Intent(context, MainActivity::class.java), flag or PendingIntent.FLAG_UPDATE_CURRENT)

    private fun message(context: Context, look: Look, title: String, words: String) =
        RemoteViews(context.packageName, R.layout.widget_message).apply {
            setTextViewText(R.id.title, title)
            setTextColor(R.id.title, look.ink)
            setTextViewText(R.id.message, words)
            setTextColor(R.id.message, look.soft)
        }

    private fun status(context: Context, look: Look, groups: JSONObject) =
        RemoteViews(context.packageName, R.layout.widget_status).apply {
            listOf(Triple("ready", R.id.ready, R.id.ready_title), Triple("way", R.id.way, R.id.way_title),
                Triple("outside", R.id.outside, R.id.outside_title)).forEach { (name, number, title) ->
                val g = groups.getJSONObject(name)
                setTextViewText(number, g.getInt("count").toString())
                setTextColor(number, look.of(g))
                setTextViewText(title, g.getString("title"))
                setTextColor(title, look.soft)
            }
            setInt(R.id.rule1, "setBackgroundColor", look.line)
            setInt(R.id.rule2, "setBackgroundColor", look.line)
        }

    private fun list(context: Context, look: Look, g: JSONObject, group: String, id: Int) =
        RemoteViews(context.packageName, R.layout.widget_list).apply {
            setTextViewText(R.id.count, g.getInt("count").toString())
            setTextColor(R.id.count, look.of(g))
            setTextViewText(R.id.title, g.getString("title"))
            setTextColor(R.id.title, look.soft)
            setInt(R.id.rule1, "setBackgroundColor", look.line)
            setTextViewText(R.id.empty, "Nothing here right now")
            setTextColor(R.id.empty, look.soft)
            setEmptyView(R.id.items, R.id.empty)
            // the address only keeps the lists of different widgets apart
            @Suppress("DEPRECATION")
            setRemoteAdapter(R.id.items, Intent(context, ItemsService::class.java).setData(Uri.parse("items://$group/$id")))
            // Android fills in which row was tapped, so this one can't be immutable
            setPendingIntentTemplate(R.id.items, open(context, if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0))
        }
}
