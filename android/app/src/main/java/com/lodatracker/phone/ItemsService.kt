package com.lodatracker.phone

import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.view.View
import android.widget.RemoteViews
import android.widget.RemoteViewsService
import org.json.JSONObject

/** The rows of a list widget. */
class ItemsService : RemoteViewsService() {
    override fun onGetViewFactory(intent: Intent): RemoteViewsFactory = Items(applicationContext, intent.data?.host ?: "")
}

private class Items(private val context: Context, private val group: String) : RemoteViewsService.RemoteViewsFactory {
    private var orders = emptyList<JSONObject>()
    private var look = Look(true)

    override fun onCreate() {}
    override fun onDestroy() {}

    override fun onDataSetChanged() {
        val data = Widgets.data(context)
        look = Look(data?.optBoolean("dark", true) ?: true)
        val all = data?.optJSONObject("groups")?.optJSONObject(group)?.optJSONArray("items")
        orders = if (all == null) emptyList() else (0 until all.length()).map { all.getJSONObject(it) }
    }

    override fun getViewAt(position: Int): RemoteViews {
        val row = RemoteViews(context.packageName, R.layout.widget_item)
        val o = orders.getOrNull(position) ?: return row
        val tags = o.getJSONArray("tags")
        row.setTextViewText(R.id.name, o.getString("name"))
        row.setTextColor(R.id.name, look.ink)
        row.setTextViewText(R.id.side, o.getString("side"))
        row.setTextColor(R.id.side, look.soft)
        row.setViewVisibility(R.id.chip, if (tags.length() > 0) View.VISIBLE else View.GONE)
        if (tags.length() > 0) {
            row.setTextViewText(R.id.tag, tags.getJSONObject(0).getString("name"))
            row.setInt(R.id.chip_back, "setColorFilter", Color.parseColor(tags.getJSONObject(0).getString("color")))
        }
        row.setViewVisibility(R.id.more, if (tags.length() > 1) View.VISIBLE else View.GONE)
        row.setTextViewText(R.id.more, "+${tags.length() - 1}")
        row.setTextColor(R.id.more, look.soft)
        row.setOnClickFillInIntent(R.id.item, Intent())
        return row
    }

    override fun getCount() = orders.size
    override fun getLoadingView(): RemoteViews? = null
    override fun getViewTypeCount() = 1
    override fun getItemId(position: Int) = position.toLong()
    override fun hasStableIds() = false
}
