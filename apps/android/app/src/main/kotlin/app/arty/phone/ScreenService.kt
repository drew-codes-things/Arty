package app.arty.phone

import android.accessibilityservice.AccessibilityService
import android.app.KeyguardManager
import android.content.ActivityNotFoundException
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.graphics.PixelFormat
import android.media.AudioManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import app.arty.core.AppFacts
import app.arty.core.PhoneState
import app.arty.core.ScreenMove
import app.arty.core.ScreenPlan
import app.arty.core.ScreenReport
import app.arty.core.ScreenRun
import app.arty.core.ScreenSeen
import app.arty.core.ScreenStep
import kotlin.concurrent.thread

private enum class Tried { WORKED, FAILED, NOT_PRESSED }

class ScreenOffReceiver(private val endTheRun: () -> Unit) : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        endTheRun()
        ScreenSwitch.readings.forget()
    }
}

class ScreenService : AccessibilityService() {
    private val handler by lazy { Handler(Looper.getMainLooper()) }
    private var run: ScreenRun? = null
    private var workedPackage = ""
    private var onEnd: (ScreenReport) -> Unit = {}
    private var notice: View? = null
    private var noticeText: TextView? = null
    private val screenOff = ScreenOffReceiver(::lookAndMove)

    override fun onServiceConnected() {
        connected = this
        registerReceiver(screenOff, IntentFilter(Intent.ACTION_SCREEN_OFF))
        thread(name = "ticks") { ScreenSwitch.untickTheBlocked(applicationContext) }
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent) = Unit

    override fun onInterrupt() = Unit

    override fun onUnbind(intent: Intent?): Boolean {
        stop("Working other apps was switched off.")
        if (connected === this) unregisterReceiver(screenOff)
        connected = null
        ScreenSwitch.readings.forget()
        return false
    }

    private fun begin(plan: ScreenPlan, app: AppFacts, shownBefore: ScreenSeen?, whenItEnds: (ScreenReport) -> Unit): String? {
        if (run != null) return "Arty is still working another app."
        ScreenSwitch.whyNot(this, app)?.let { return it }
        val launch = packageManager.getLaunchIntentForPackage(app.packageName) ?: return "${app.label} couldn't be opened."
        if (!showNotice()) return "The notice with Stop couldn't be shown, so nothing was started."
        run = ScreenRun(plan, app, ScreenSwitch.rules(this), SystemClock.elapsedRealtime(), shownBefore)
        workedPackage = app.packageName
        onEnd = whenItEnds
        try {
            startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        } catch (error: ActivityNotFoundException) {
            stop("The app couldn't be opened.")
            return null
        }
        noticeText?.text = run?.progress
        handler.postDelayed(::lookAndMove, LOOK_EVERY_MS)
        return null
    }

    private fun lookAndMove() {
        handler.removeCallbacksAndMessages(null)
        val running = run ?: return
        if (notice?.isAttachedToWindow != true) return stop("The notice with Stop was gone.")
        val seen = readScreen(this, workedPackage)
        when (val move = running.nextMove(seen.screen, phoneState(), SystemClock.elapsedRealtime())) {
            is ScreenMove.End -> return end(move.report)
            is ScreenMove.Act -> when (act(move, seen)) {
                Tried.WORKED -> running.stepWorked(SystemClock.elapsedRealtime())
                Tried.FAILED -> running.stepFailed(SystemClock.elapsedRealtime())
                Tried.NOT_PRESSED -> running.stepNotTried(SystemClock.elapsedRealtime())
            }
            ScreenMove.Wait -> Unit
        }
        noticeText?.text = running.progress
        handler.postDelayed(::lookAndMove, LOOK_EVERY_MS)
    }

    private fun act(move: ScreenMove.Act, seen: SeenNodes): Tried = when (move.step.kind) {
        ScreenStep.Kind.TAP -> tried(move.index?.let(seen::nodeIfUnchanged)) { it.performAction(AccessibilityNodeInfo.ACTION_CLICK) }
        ScreenStep.Kind.TYPE -> tried(move.index?.let(seen::nodeIfUnchanged)) {
            it.performAction(
                AccessibilityNodeInfo.ACTION_SET_TEXT,
                Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, move.step.text) },
            )
        }
        ScreenStep.Kind.SCROLL_DOWN -> tried(seen.scrollable) { it.performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD) }
        ScreenStep.Kind.SCROLL_UP -> tried(seen.scrollable) { it.performAction(AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD) }
        ScreenStep.Kind.BACK -> if (performGlobalAction(GLOBAL_ACTION_BACK)) Tried.WORKED else Tried.FAILED
    }

    private fun tried(node: AccessibilityNodeInfo?, press: (AccessibilityNodeInfo) -> Boolean): Tried = when {
        node == null -> Tried.NOT_PRESSED
        press(node) -> Tried.WORKED
        else -> Tried.FAILED
    }

    private fun phoneState() = PhoneState(
        screenIsOn = getSystemService(PowerManager::class.java).isInteractive,
        isLocked = getSystemService(KeyguardManager::class.java).isKeyguardLocked,
        inCall = getSystemService(AudioManager::class.java).mode != AudioManager.MODE_NORMAL,
        isSwitchedOn = ScreenSwitch.isOn(this),
    )

    private fun stop(why: String) {
        run?.let { end(it.stop(why)) }
    }

    private fun end(report: ScreenReport) {
        run = null
        handler.removeCallbacksAndMessages(null)
        hideNotice()
        if (!report.isInterrupted) packageManager.getLaunchIntentForPackage(packageName)?.let(::startActivity)
        onEnd(report)
        onEnd = {}
    }

    private fun showNotice(): Boolean {
        val padding = (NOTICE_PADDING_DP * resources.displayMetrics.density).toInt()
        val text = TextView(this).apply { setTextColor(Color.WHITE) }
        val stop = Button(this).apply {
            this.text = "Stop"
            setOnClickListener { stop("You pressed Stop.") }
        }
        val row = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.BLACK)
            setPadding(padding, 0, padding, 0)
            addView(text, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(stop)
        }
        val place = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.OPAQUE,
        ).apply { gravity = Gravity.BOTTOM }
        return try {
            getSystemService(WindowManager::class.java).addView(row, place)
            notice = row
            noticeText = text
            true
        } catch (error: WindowManager.BadTokenException) {
            false
        }
    }

    private fun hideNotice() {
        notice?.takeIf { it.isAttachedToWindow }?.let { getSystemService(WindowManager::class.java).removeViewImmediate(it) }
        notice = null
        noticeText = null
    }

    companion object {
        private const val LOOK_EVERY_MS = 400L
        private const val NOTICE_PADDING_DP = 16
        private var connected: ScreenService? = null

        val isConnected: Boolean get() = connected != null

        fun start(plan: ScreenPlan, app: AppFacts, shownBefore: ScreenSeen?, whenItEnds: (ScreenReport) -> Unit): String? =
            connected.let { if (it == null) "Working other apps is off in Android's accessibility settings." else it.begin(plan, app, shownBefore, whenItEnds) }
    }
}
