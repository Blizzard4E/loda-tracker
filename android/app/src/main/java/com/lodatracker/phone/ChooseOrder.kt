package com.lodatracker.phone

import android.app.Activity
import android.app.AlertDialog
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.os.Bundle

/** Which package a "Loda package" widget shows. Opens when one is added, and from its own settings later. */
class ChooseOrder : Activity() {
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        val id = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
        val result = Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id)
        setResult(RESULT_CANCELED, result)
        if (id == AppWidgetManager.INVALID_APPWIDGET_ID) return finish()
        val orders = Widgets.orders(this).filter { it.getString("stage") != "picked" }
        val numbers = listOf("") + orders.map { it.getString("no") }
        val names = listOf("Always the next one to pick up") + orders.map { it.getString("name") }
        AlertDialog.Builder(this).setTitle("Which package?")
            .setSingleChoiceItems(names.toTypedArray(), maxOf(0, numbers.indexOf(Widgets.chosen(this, id)))) { _, n ->
                Widgets.choose(this, id, numbers[n])
                setResult(RESULT_OK, result)
                finish()
            }
            .setOnCancelListener { finish() }
            .show()
    }
}
