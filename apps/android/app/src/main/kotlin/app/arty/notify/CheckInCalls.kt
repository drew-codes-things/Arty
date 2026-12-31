package app.arty.notify

import android.Manifest
import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioManager
import android.media.RingtoneManager
import android.os.Build
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import app.arty.LaunchToken
import app.arty.MainActivity
import app.arty.R
import app.arty.core.Announcement
import app.arty.core.ArtyClient
import app.arty.core.ArtyException
import app.arty.core.CheckInNotice
import app.arty.core.CheckInWaiting
import app.arty.core.CheckIns
import app.arty.core.HiddenText
import app.arty.core.NotificationCategory
import app.arty.core.RingConditions
import app.arty.core.RingTurn
import app.arty.newArtyClient
import java.util.UUID
import kotlin.concurrent.thread

object CheckInCalls {
    private const val TAG = "Arty"
    private const val PREFS = "check-ins"
    private const val ALLOWED = "ringAllowed"
    private const val APP_NAME = "appName"
    private const val APP_NAME_ID_CHARS = 8
    private const val RING_CHANNEL = "arty-check-in-call"
    private const val QUIET_CHANNEL = "arty-check-in-quiet"
    private const val NOTIFICATION_TAG = "check-in"
    private const val SEVERAL = 0L
    private const val MS_PER_SECOND = 1000.0
    const val EXTRA_START = "startCheckIn"
    const val EXTRA_DUE = "checkInDue"
    const val EXTRA_BY_CALL = "checkInByCall"
    const val EXTRA_OPEN_PAGE = "openCheckIns"

    @Volatile private var isInArtyCall = false
    private val ringTurn = RingTurn()
    @Volatile private var lastReportAtMs: Long? = null

    class Seen(val waiting: List<CheckInWaiting>?, val isQuietNow: Boolean?)

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun isAllowed(context: Context): Boolean = prefs(context).getBoolean(ALLOWED, false)

    fun setAllowed(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(ALLOWED, on).apply()
        if (on) ensureChannels(context)
    }

    fun isBlocked(context: Context): Boolean =
        !NotificationSwitches.isOn(context, NotificationCategory.Arty) || NotificationSwitches.blockedByAndroid(context, NotificationCategory.Arty)

    private fun canRing(context: Context) = isAllowed(context) && !isBlocked(context) && LiveConnection.enabled(context)

    @Synchronized
    private fun appName(context: Context): String = prefs(context).getString(APP_NAME, null)
        ?: "android-${UUID.randomUUID().toString().take(APP_NAME_ID_CHARS)}".also { prefs(context).edit().putString(APP_NAME, it).apply() }

    fun reportIfDue(context: Context, client: ArtyClient) {
        if (canRing(context) && CheckIns.isReportDue(lastReportAtMs, SystemClock.elapsedRealtime())) report(context, client)
    }

    fun report(context: Context, client: ArtyClient) {
        lastReportAtMs = SystemClock.elapsedRealtime()
        try {
            client.reportCheckInApp(appName(context), canRing(context), isInArtyCall)
        } catch (error: ArtyException) {
            Log.i(TAG, "couldn't say whether this phone can ring (status ${error.status})")
        }
    }

    fun look(client: ArtyClient): Seen = Seen(orNull { client.checkInsWaiting() }, orNull { client.isQuietNow() })

    private fun <T> orNull(read: () -> T): T? = try {
        read()
    } catch (error: ArtyException) {
        Log.w(TAG, "couldn't look at what waits (status ${error.status})")
        null
    }

    fun beginArtyCall(context: Context) {
        isInArtyCall = true
        val cutShort = ringTurn.cutShort(SystemClock.elapsedRealtime()) ?: return
        clear(context, cutShort.id)
        waitAsMissed(context, cutShort)
    }

    fun endArtyCall() {
        isInArtyCall = false
    }

    private fun waitAsMissed(context: Context, waiting: CheckInWaiting) {
        showPastDue(context, waiting)
        thread {
            try {
                newArtyClient(context).stepCheckIn(waiting.id, CheckIns.MISSED, waiting.due)
            } catch (error: ArtyException) {
                Log.w(TAG, "couldn't tell Arty about a missed check-in (status ${error.status})")
            }
        }
    }

    private fun isInPhoneCall(context: Context) = context.getSystemService(AudioManager::class.java).mode != AudioManager.MODE_NORMAL

    private fun conditions(context: Context, isQuietNow: Boolean?, id: Long?, wasPutOff: Boolean): RingConditions {
        val audio = context.getSystemService(AudioManager::class.java)
        val filter = context.getSystemService(NotificationManager::class.java).currentInterruptionFilter
        return RingConditions(
            isAllowed = canRing(context),
            isQuietNow = isQuietNow,
            isInCall = isInArtyCall || isInPhoneCall(context) || Announcements.isQuiet,
            isPhoneSilent = audio.ringerMode != AudioManager.RINGER_MODE_NORMAL || filter > NotificationManager.INTERRUPTION_FILTER_ALL,
            isAnotherRinging = id != null && ringTurn.isTakenByAnother(id, SystemClock.elapsedRealtime()),
            wasPutOff = wasPutOff || Announcements.isQuiet,
        )
    }

    fun show(context: Context, item: Announcement, seen: Seen) {
        val id = item.checkIn
        if (id == null || seen.waiting == null) return post(context, SEVERAL, quiet(context, item.title, null))
        showWaiting(context, id, seen.waiting.firstOrNull { it.id == id }, seen.isQuietNow, wasPutOff = false)
    }

    fun ringAgain(context: Context, client: ArtyClient, id: Long, due: Double) {
        val seen = look(client)
        if (seen.waiting == null) return
        val waiting = seen.waiting.firstOrNull { it.id == id }
        if (waiting == null || waiting.due == due) showWaiting(context, id, waiting, seen.isQuietNow, wasPutOff = true)
    }

    @Synchronized
    private fun showWaiting(context: Context, id: Long, waiting: CheckInWaiting?, isQuietNow: Boolean?, wasPutOff: Boolean) {
        when (CheckIns.noticeFor(waiting, conditions(context, isQuietNow, waiting?.id, wasPutOff), nowSeconds())) {
            CheckInNotice.Ring -> startRinging(context, waiting!!)
            CheckInNotice.Later -> ringLater(context, waiting!!)
            CheckInNotice.Message -> post(context, waiting!!.id, message(context, waiting))
            CheckInNotice.Quiet -> post(context, waiting!!.id, quiet(context, waiting.title, waiting))
            CheckInNotice.Nothing -> clear(context, id)
        }
    }

    private fun startRinging(context: Context, waiting: CheckInWaiting) {
        post(context, waiting.id, ring(context, waiting))
        thread { stopForPhoneCall(context, waiting) }
    }

    private fun stopForPhoneCall(context: Context, waiting: CheckInWaiting) {
        val cutShort = ringTurn.cutShortWhen(waiting.id, { isInPhoneCall(context) || Announcements.isQuiet }, SystemClock::elapsedRealtime, Thread::sleep) ?: return
        clear(context, cutShort.id)
        ringLater(context, cutShort)
    }

    private fun ringLater(context: Context, waiting: CheckInWaiting) {
        showPastDue(context, waiting)
        context.getSystemService(AlarmManager::class.java).setAndAllowWhileIdle(
            AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + CheckIns.LATER_MS, CheckInReceiver.again(context, waiting),
        )
    }

    internal fun showPastDue(context: Context, waiting: CheckInWaiting) = post(context, waiting.id, quiet(context, waiting.title, waiting))

    fun clear(context: Context, id: Long) {
        ringTurn.end(id)
        NotificationManagerCompat.from(context).cancel(NOTIFICATION_TAG, id.toInt())
    }

    private fun nowSeconds() = System.currentTimeMillis() / MS_PER_SECOND

    private fun post(context: Context, id: Long, builder: NotificationCompat.Builder) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        ensureChannels(context)
        val notification = builder.setSmallIcon(R.drawable.ic_notification).build()
        if (notification.channelId == RING_CHANNEL) notification.flags = notification.flags or NotificationCompat.FLAG_INSISTENT
        try {
            NotificationManagerCompat.from(context).notify(NOTIFICATION_TAG, id.toInt(), notification)
        } catch (error: SecurityException) {
            Log.w(TAG, "notifications are off for Arty", error)
        }
    }

    private fun ring(context: Context, waiting: CheckInWaiting): NotificationCompat.Builder {
        val ringMs = CheckIns.ringMs(waiting, nowSeconds())
        ringTurn.begin(waiting, SystemClock.elapsedRealtime() + ringMs)
        val declined = CheckInReceiver.afterRing(context, waiting, System.currentTimeMillis() + ringMs)
        return NotificationCompat.Builder(context, RING_CHANNEL)
            .setContentTitle(HiddenText.marked(waiting.title))
            .setContentText("Arty is calling")
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setOngoing(true)
            .setTimeoutAfter(ringMs)
            .setDeleteIntent(declined)
            .setContentIntent(start(context, waiting, byCall = true))
            .addAction(0, "Answer", start(context, waiting, byCall = true))
            .addAction(0, "Decline", CheckInReceiver.decline(context, waiting))
    }

    private fun message(context: Context, waiting: CheckInWaiting) = withButtons(
        context, waiting,
        NotificationCompat.Builder(context, NotificationCategory.Arty.channelId)
            .setContentTitle(HiddenText.marked(waiting.title)).setContentIntent(start(context, waiting, byCall = false)).setAutoCancel(true),
    )

    private fun quiet(context: Context, title: String, waiting: CheckInWaiting?): NotificationCompat.Builder {
        val entry = NotificationCompat.Builder(context, QUIET_CHANNEL)
            .setContentTitle(HiddenText.marked(title)).setContentIntent(openPage(context)).setAutoCancel(true).setPriority(NotificationCompat.PRIORITY_LOW)
        return if (waiting == null) entry else withButtons(context, waiting, entry)
    }

    private fun withButtons(context: Context, waiting: CheckInWaiting, builder: NotificationCompat.Builder) = builder
        .addAction(0, "Start", start(context, waiting, byCall = false))
        .addAction(NotificationCompat.Action.Builder(0, "Skip", CheckInReceiver.skip(context, waiting)).setAuthenticationRequired(true).build())

    private fun start(context: Context, waiting: CheckInWaiting, byCall: Boolean): PendingIntent = activity(context, "start-${waiting.id}-$byCall") {
        putExtra(EXTRA_START, waiting.id).putExtra(EXTRA_DUE, waiting.due).putExtra(EXTRA_BY_CALL, byCall)
    }

    private fun openPage(context: Context): PendingIntent = activity(context, "page") { putExtra(EXTRA_OPEN_PAGE, true) }

    private fun activity(context: Context, name: String, extras: Intent.() -> Intent): PendingIntent = PendingIntent.getActivity(
        context, 0,
        LaunchToken.stamp(context, Intent(context, MainActivity::class.java)).extras().setAction("$NOTIFICATION_TAG-$name")
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    private fun ensureChannels(context: Context) {
        Announcements.ensureChannels(context)
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(QUIET_CHANNEL, "Past-due check-ins", NotificationManager.IMPORTANCE_LOW).apply {
            description = "Check-ins you haven't answered, without a sound"
        })
        manager.createNotificationChannel(NotificationChannel(RING_CHANNEL, "Check-in calls", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "Rings when a check-in comes as a voice call"
            enableVibration(true)
            setSound(
                RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE),
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build(),
            )
        })
    }
}

class CheckInReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getLongExtra(EXTRA_ID, -1)
        val due = intent.getDoubleExtra(CheckInCalls.EXTRA_DUE, Double.NaN)
        if (id < 0 || due.isNaN()) return
        if (intent.getBooleanExtra(EXTRA_AGAIN, false)) return inBackground { CheckInCalls.ringAgain(context, newArtyClient(context), id, due) }
        val step = intent.getStringExtra(EXTRA_STEP)
            ?: CheckIns.stepAfterRing(System.currentTimeMillis(), intent.getLongExtra(EXTRA_RING_ENDS, 0))
        if (step == CheckIns.DECLINED) CheckInCalls.clear(context, id)
        inBackground {
            try {
                val waiting = newArtyClient(context).stepCheckIn(id, step, due).waiting
                if (step == CheckIns.SKIP) CheckInCalls.clear(context, id)
                if (step == CheckIns.MISSED && waiting != null) CheckInCalls.showPastDue(context, waiting)
            } catch (error: ArtyException) {
                Log.w("Arty", "couldn't tell Arty about a check-in (status ${error.status})")
            }
        }
    }

    private fun inBackground(work: () -> Unit) {
        val pending = goAsync()
        thread {
            work()
            pending.finish()
        }
    }

    companion object {
        private const val EXTRA_ID = "checkIn"
        private const val EXTRA_STEP = "step"
        private const val EXTRA_AGAIN = "again"
        private const val EXTRA_RING_ENDS = "ringEnds"

        fun skip(context: Context, waiting: CheckInWaiting) = intent(context, waiting, CheckIns.SKIP) { putExtra(EXTRA_STEP, CheckIns.SKIP) }

        fun decline(context: Context, waiting: CheckInWaiting) = intent(context, waiting, CheckIns.DECLINED) { putExtra(EXTRA_STEP, CheckIns.DECLINED) }

        fun afterRing(context: Context, waiting: CheckInWaiting, endsAtMs: Long) =
            intent(context, waiting, "after-ring") { putExtra(EXTRA_RING_ENDS, endsAtMs) }

        fun again(context: Context, waiting: CheckInWaiting) = intent(context, waiting, "again") { putExtra(EXTRA_AGAIN, true) }

        private fun intent(context: Context, waiting: CheckInWaiting, name: String, extras: Intent.() -> Intent): PendingIntent = PendingIntent.getBroadcast(
            context, 0,
            Intent(context, CheckInReceiver::class.java).setAction("check-in-$name-${waiting.id}")
                .putExtra(EXTRA_ID, waiting.id).putExtra(CheckInCalls.EXTRA_DUE, waiting.due).extras(),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
    }
}
