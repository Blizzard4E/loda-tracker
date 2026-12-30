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
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Dark or light, as chosen in the app. The home screen draws the widgets and only knows the phone's own
    mode, so their colours are always set from here. */
class Look(private val dark: Boolean) {
    val background = if (dark) R.drawable.widget_dark else R.drawable.widget_light
    val ink = Color.parseColor(if (dark) "#ecebe7" else "#1c1b19")
    val soft = Color.parseColor(if (dark) "#a19d95" else "#6b675f")
    val line = Color.parseColor(if (dark) "#31302d" else "#e4e1db")
    val ready = Color.parseColor(if (dark) "#4fc489" else "#18794e")
    val empty = Color.parseColor(if (dark) "#45433f" else "#cfcbc3")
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

class OrderWidget : StatusWidget() {
    override fun onDeleted(context: Context, ids: IntArray) = ids.forEach { Widgets.choose(context, it, "") }
}

/** The same words as app/ui/pickup.js. They depend on today, so they are made while drawing. */
class PickupWords(o: JSONObject, now: LocalDateTime = LocalDateTime.now()) {
    val day: String
    val time: String
    private val guess: Boolean
    val line get() = when {
        !guess -> if (time.startsWith("about")) "$day, $time" else day
        "–" in day -> "About $day (guess)"
        else -> "$day (guess)"
    }

    init {
        val p = o.optJSONObject("pickup")
        val today = now.toLocalDate()
        val to = p?.let { LocalDate.parse(it.getString("to")) }
        val at = if (p == null || p.isNull("time")) null else LocalTime.parse(p.getString("time"))
        guess = p != null && !p.getBoolean("sure") && !to!!.isBefore(today)
        time = when {
            to == null || to.isBefore(today) || at == null -> ""
            to == today && !now.toLocalTime().isBefore(at) -> "waiting for Loda's message"
            else -> "about " + at.format(DateTimeFormatter.ofPattern("h:mm a", Locale.US))
        }
        day = when {
            to == null -> ""
            to.isBefore(today) -> "Later than expected"
            time.startsWith("waiting") -> "Any time now"
            else -> {
                val from = maxOf(LocalDate.parse(p.getString("from")), today)
                val short = DateTimeFormatter.ofPattern("MMM d", Locale.US)
                when {
                    from != to -> if (from.month == to.month) "${from.format(short)}–${to.dayOfMonth}" else "${from.format(short)} – ${to.format(short)}"
                    to == today -> "Today"
                    to == today.plusDays(1) -> "Tomorrow"
                    else -> to.format(short)
                }
            }
        }
    }
}

/** Draws from the last answer of mobile.widgets(), so Python doesn't have to be running. */
object Widgets {
    val ALL = listOf(StatusWidget::class.java to null, ReadyWidget::class.java to "ready", ComingWidget::class.java to "way", WaitingWidget::class.java to "outside",
        OrderWidget::class.java to "order")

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
        if (!f.exists() || f.readText() != json) {
            val new = File(f.path + ".new")
            new.writeText(json)
            new.renameTo(f)
        }
        drawAll(context)
    }

    /** Every order Loda knows, the closest to pickup first. */
    fun orders(context: Context): List<JSONObject> {
        val all = data(context)?.optJSONArray("orders") ?: return emptyList()
        return (0 until all.length()).map { all.getJSONObject(it) }
    }
    private fun choices(context: Context) = context.getSharedPreferences("widgets", Context.MODE_PRIVATE)
    /** The number of the package a widget shows, or "" for the next one to pick up. */
    fun chosen(context: Context, id: Int) = choices(context).getString("order$id", "") ?: ""
    fun choose(context: Context, id: Int, no: String) {
        choices(context).edit().apply { if (no.isEmpty()) remove("order$id") else putString("order$id", no) }.apply()
        drawAll(context)
    }

    /** The five stages: those reached in the colour of the last one, and Ready always green. */
    fun steps(w: RemoteViews, look: Look, o: JSONObject) {
        listOf(R.id.step1, R.id.step2, R.id.step3, R.id.step4, R.id.step5).forEachIndexed { n, view ->
            val reached = n < o.getInt("at")
            w.setImageViewResource(view, if (n == 3 && !reached) R.drawable.step_goal else R.drawable.step)
            w.setInt(view, "setColorFilter", if (reached) look.of(o) else if (n == 3) look.ready else look.empty)
        }
        w.setContentDescription(R.id.steps, o.getString("left"))
    }

    fun drawAll(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        ALL.forEach { (type, group) -> manager.getAppWidgetIds(ComponentName(context, type)).forEach { draw(context, manager, it, group) } }
    }

    private fun draw(context: Context, manager: AppWidgetManager, id: Int, group: String?) {
        val data = data(context)
        val look = Look(data?.optBoolean("dark", true) ?: true)
        val ready = data != null && data.getBoolean("ready")
        val order = if (group != "order") null else chosen(context, id).let { no ->
            orders(context).firstOrNull { if (no.isEmpty()) it.getString("stage") != "picked" else it.getString("no") == no } }
        val w = when {
            !ready -> message(context, look, "Loda Tracker", "Tap to set up")
            group == "order" -> if (order != null) order(context, look, order) else
                message(context, look, "Nothing to pick up", if (chosen(context, id).isEmpty()) "The next package shows here by itself" else "That package is no longer in Loda. Hold this widget to choose another")
            group == null -> status(context, look, data!!.getJSONObject("groups"))
            else -> list(context, look, data!!.getJSONObject("groups").getJSONObject(group), group, id)
        }
        w.setInt(android.R.id.background, "setBackgroundResource", look.background)
        w.setOnClickPendingIntent(android.R.id.background, open(context, PendingIntent.FLAG_IMMUTABLE))
        if (ready && (group != "order" || order != null)) {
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
        if (group != null && group != "order") @Suppress("DEPRECATION") manager.notifyAppWidgetViewDataChanged(id, R.id.items)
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

    private fun order(context: Context, look: Look, o: JSONObject) =
        RemoteViews(context.packageName, R.layout.widget_order).apply {
            val words = PickupWords(o)
            val stage = o.getString("stage")
            setTextViewText(R.id.name, o.getString("name"))
            setTextColor(R.id.name, look.ink)
            tag(this, o)
            setTextViewText(R.id.big, when {
                stage == "ready" || stage == "picked" || words.day.isEmpty() -> o.getString("label")
                words.time.startsWith("about") -> words.line
                else -> words.day
            })
            setTextColor(R.id.big, if (stage == "ready") look.ready else look.ink)
            setTextViewText(R.id.sub, when {
                stage == "ready" -> "Pick it up now"
                stage == "picked" -> o.getString("side")
                words.time.startsWith("waiting") -> "Waiting for Loda's message"
                words.line.endsWith("(guess)") -> "${o.getString("left")}, date is a guess"
                else -> o.getString("left")
            })
            setTextColor(R.id.sub, look.soft)
            steps(this, look, o)
            listOf(R.id.label1, R.id.label2, R.id.label3, R.id.label4, R.id.label5).forEachIndexed { n, view ->
                setTextColor(view, if (n == 3) look.ready else if (n == o.getInt("at") - 1) look.ink else look.soft)
            }
        }

    fun tag(w: RemoteViews, o: JSONObject) {
        val tags = o.getJSONArray("tags")
        w.setViewVisibility(R.id.chip, if (tags.length() > 0) View.VISIBLE else View.GONE)
        if (tags.length() > 0) {
            w.setTextViewText(R.id.tag, tags.getJSONObject(0).getString("name"))
            w.setInt(R.id.chip_back, "setColorFilter", Color.parseColor(tags.getJSONObject(0).getString("color")))
        }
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
