package app.arty.wake

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.core.app.ServiceCompat
import app.arty.core.HeyArtyWords
import app.arty.core.NameHeard
import app.arty.core.NameListener
import app.arty.core.NameListening
import app.arty.core.NameWatch
import app.arty.core.OwnVoiceWords
import app.arty.core.WakeConditions
import app.arty.core.WakeSpotter

class NameService : Service() {
    private val microphone = PhoneMicrophone()
    private val listening = NameListening(
        { OnnxModels.nameSpotter(this) }, ::watchWith, { NameNotices.canShowListening(this) }, { giveUp(it) }, OnnxModels.voice::forget,
    )
    private var toldNotFollowedAt: Long? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            HeyArty.setOn(this, false)
            return START_NOT_STICKY
        }
        if (listening.isRunning) {
            if (intent?.action == ACTION_SWIPED) NameNotices.showStatus(this, HeyArty.status)
            return START_STICKY
        }
        if (intent?.action == ACTION_SWIPED || !HeyArty.isOn(this)) return giveUp(null)
        if (!NameNotices.canShowListening(this)) return giveUp(HeyArtyWords.NEEDS_NOTICE)
        if (intent == null || !showListening()) return giveUp(HeyArtyWords.NOT_LISTENING)
        NameNotices.clear(this)
        HeyArty.status = HeyArtyWords.STARTING
        listening.start()
        return START_STICKY
    }

    private fun showListening(): Boolean = try {
        ServiceCompat.startForeground(
            this, NameNotices.LISTENING_ID, NameNotices.listening(this, HeyArtyWords.STARTING),
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0,
        )
        true
    } catch (error: SecurityException) {
        refused(error)
    } catch (error: IllegalStateException) {
        refused(error)
    }

    private fun refused(error: Exception): Boolean {
        Log.w("Arty", "Android didn't let the listening start", error)
        return false
    }

    private fun giveUp(why: String?): Int {
        if (why != null) NameNotices.tellNotListening(this, why)
        stopSelf()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        listening.stop()
        if (!HeyArty.isOn(this)) HeyArty.status = HeyArtyWords.OFF
        super.onDestroy()
    }

    private fun watchWith(spotter: WakeSpotter) = NameWatch(
        microphone, NameListener(spotter) { HeyArty.ownVoice(this).isOn }, ::conditions, ::tell, ::answer, Thread::sleep,
    )

    private fun tell(status: String) {
        if (listening.isStopped || status == HeyArty.status) return
        HeyArty.status = status
        NameNotices.showStatus(this, status)
    }

    private fun conditions(): WakeConditions {
        val audio = getSystemService(AudioManager::class.java)
        return WakeConditions(
            isInCall = audio.mode != AudioManager.MODE_NORMAL,
            isAnotherRecording = audio.activeRecordingConfigurations.any { it.clientAudioSessionId != microphone.session },
            isArtyBusy = HeyArty.isArtyTalking,
            isSavingBattery = getSystemService(PowerManager::class.java).isPowerSaveMode,
        )
    }

    private fun answer(heard: NameHeard) {
        val instead = heard.voice?.let(::whyNotFollowed)
        when {
            instead != null -> tellNotFollowed(instead)
            HeyArty.isArtyOnScreen -> startActivity(NameNotices.talkIntent(this))
            else -> NameNotices.tellHeard(this)
        }
    }

    private fun whyNotFollowed(voice: ShortArray): String? =
        OwnVoiceWords.insteadOfListening(HeyArty.ownVoice(this).verdict(voice), HeyArty.voiceModelFile(this).isHere)

    private fun tellNotFollowed(words: String) {
        val now = SystemClock.elapsedRealtime()
        val lastTold = toldNotFollowedAt
        if (words == OwnVoiceWords.ONLY_THE_TAUGHT_VOICE) {
            if (lastTold != null && now - lastTold < TOLD_AGAIN_AFTER_MS) return
            toldNotFollowedAt = now
        }
        NameNotices.tellNotFollowed(this, words)
    }

    companion object {
        private const val ACTION_START = "app.arty.wake.START"
        private const val ACTION_STOP = "app.arty.wake.STOP"
        private const val ACTION_SWIPED = "app.arty.wake.SWIPED"
        private const val TOLD_AGAIN_AFTER_MS = 10 * 60 * 1000L

        fun startIntent(context: Context): Intent = Intent(context, NameService::class.java).setAction(ACTION_START)

        fun stopIntent(context: Context): Intent = Intent(context, NameService::class.java).setAction(ACTION_STOP)

        fun swipedIntent(context: Context): Intent = Intent(context, NameService::class.java).setAction(ACTION_SWIPED)
    }
}
