package com.lodatracker.phone

import android.app.AlarmManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.PersistableBundle
import android.util.Log
import kotlin.concurrent.thread

/** Checks while the app is closed. An alarm starts one at its time; an hourly job catches what was missed
    and brings changes from the other device. Android may be late with
    the job, to save battery. */
object Background {
    private const val HOUR = 60 * 60 * 1000L

    fun plan(context: Context, at: Long) {
        val jobs = context.getSystemService(JobScheduler::class.java)
        if (jobs.getPendingJob(1) == null) jobs.schedule(job(context, 1).setPeriodic(HOUR).setPersisted(true).build())
        val alarm = PendingIntent.getBroadcast(context, 0, Intent(context, Wake::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val alarms = context.getSystemService(AlarmManager::class.java)
        if (at <= 0) alarms.cancel(alarm)
        else if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at + 1000, alarm)
        else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at + 1000, alarm)
    }

    /** check: whatever the time is, because someone asked for it. */
    fun now(context: Context, check: Boolean = false) {
        val b = job(context, if (check) 3 else 2).setExtras(PersistableBundle().apply { putBoolean("check", check) })
        if (check) b.setRequiredNetworkType(JobInfo.NETWORK_TYPE_NONE) // without internet it says so, instead of waiting
        if (Build.VERSION.SDK_INT >= 31) b.setExpedited(true) else if (check) b.setOverrideDeadline(0)
        context.getSystemService(JobScheduler::class.java).schedule(b.build())
    }

    private fun job(context: Context, id: Int) =
        JobInfo.Builder(id, ComponentName(context, Work::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
}

/** The time of a check, a restarted phone, or a new version of the app. */
class Wake : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val check = intent.action == CHECK
        if (check) {
            if (Widgets.checking) return
            Widgets.checking = true
            Widgets.drawAll(context)
        }
        Background.now(context, check)
    }

    companion object { const val CHECK = "com.lodatracker.phone.CHECK" }
}

class Work : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        thread {
            try {
                Background.plan(this, Backend.get(this).callAttr("scheduled", params.extras.getBoolean("check")).toLong())
            } catch (e: Throwable) {
                Log.e("LodaTracker", "background work: ${e.javaClass.simpleName}")
            }
            if (params.extras.getBoolean("check")) Widgets.ended(this)
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters) = false // the hourly job tries again
}
