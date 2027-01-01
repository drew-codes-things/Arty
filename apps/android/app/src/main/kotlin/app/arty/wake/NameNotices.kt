package app.arty.wake

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import app.arty.LaunchToken
import app.arty.MainActivity
import app.arty.R
import app.arty.core.HeyArtyWords
import app.arty.notify.NotificationSwitches
import app.arty.widget.ArtyWidget

object NameNotices {
    const val LISTENING_ID = 4
    private const val HEARD_ID = 5
    private const val LISTENING_CHANNEL = "hey-arty-listening"
    private const val HEARD_CHANNEL = "hey-arty-heard"
    private const val HEARD_SHOWN_MS = 30_000L
    private const val OPEN_REQUEST = 20
    private const val TALK_REQUEST = 21
    private const val STOP_REQUEST = 22
    private const val SWIPED_REQUEST = 23

    fun canShowListening(context: Context): Boolean {
        val notices = context.getSystemService(NotificationManager::class.java)
        if (notices.getNotificationChannel(LISTENING_CHANNEL) == null) ensureChannels(context)
        return canShow(NotificationSwitches.appNotificationsOff(context), notices.getNotificationChannel(LISTENING_CHANNEL)?.importance)
    }

    fun canShow(areAllOff: Boolean, importance: Int?): Boolean =
        !areAllOff && importance != null && importance != NotificationManager.IMPORTANCE_NONE

    fun listening(context: Context, status: String): Notification = builder(context, LISTENING_CHANNEL)
        .setContentTitle(HeyArtyWords.TITLE)
        .setContentText(status)
        .setOngoing(true)
        .setOnlyAlertOnce(true)
        .setShowWhen(false)
        .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
        .setContentIntent(open(context))
        .setDeleteIntent(PendingIntent.getService(context, SWIPED_REQUEST, NameService.swipedIntent(context), PendingIntent.FLAG_IMMUTABLE))
        .addAction(0, HeyArtyWords.STOP, PendingIntent.getService(context, STOP_REQUEST, NameService.stopIntent(context), PendingIntent.FLAG_IMMUTABLE))
        .build()

    fun showStatus(context: Context, status: String) = post(context, LISTENING_ID, listening(context, status))

    fun tellHeard(context: Context) = tell(context, HeyArtyWords.HEARD_TITLE, HeyArtyWords.HEARD, talk(context))

    fun tellNotFollowed(context: Context, words: String) = tell(context, HeyArtyWords.TITLE, words, open(context))

    private fun tell(context: Context, title: String, words: String, onTap: PendingIntent) = post(
        context, HEARD_ID,
        builder(context, HEARD_CHANNEL).setContentTitle(title).setContentText(words).setStyle(NotificationCompat.BigTextStyle().bigText(words))
            .setPriority(NotificationCompat.PRIORITY_HIGH).setAutoCancel(true).setTimeoutAfter(HEARD_SHOWN_MS).setContentIntent(onTap).build(),
    )

    fun tellNotListening(context: Context, why: String = HeyArtyWords.NOT_LISTENING) {
        HeyArty.status = why
        post(
            context, HEARD_ID,
            builder(context, LISTENING_CHANNEL).setContentTitle(HeyArtyWords.NOT_LISTENING_TITLE).setContentText(why)
                .setStyle(NotificationCompat.BigTextStyle().bigText(why)).setAutoCancel(true).setContentIntent(open(context)).build(),
        )
    }

    fun clear(context: Context) = NotificationManagerCompat.from(context).cancel(HEARD_ID)

    fun talkIntent(context: Context): Intent = LaunchToken.stamp(context, Intent(context, MainActivity::class.java))
        .putExtra(ArtyWidget.EXTRA_ACTION, ArtyWidget.TALK)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)

    private fun talk(context: Context) = PendingIntent.getActivity(
        context, TALK_REQUEST, talkIntent(context), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun open(context: Context) = PendingIntent.getActivity(context, OPEN_REQUEST, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)

    private fun builder(context: Context, channel: String): NotificationCompat.Builder {
        ensureChannels(context)
        return NotificationCompat.Builder(context, channel).setSmallIcon(R.drawable.ic_notification)
    }

    private fun ensureChannels(context: Context) = context.getSystemService(NotificationManager::class.java).createNotificationChannels(
        listOf(
            NotificationChannel(LISTENING_CHANNEL, "Listening for \"Hey Arty\"", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while this phone listens for \"Hey Arty\", with the button to stop"
                setShowBadge(false)
            },
            NotificationChannel(HEARD_CHANNEL, "\"Hey Arty\" was heard", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Comes with a sound when the name was heard while Arty is not on the screen"
            },
        ),
    )

    private fun post(context: Context, id: Int, notification: Notification) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        try {
            NotificationManagerCompat.from(context).notify(id, notification)
        } catch (error: SecurityException) {
            Log.w("Arty", "notifications are off for Arty", error)
        }
    }
}
