package app.arty.core

data class CheckInWaiting(
    val id: Long,
    val title: String,
    val due: Double,
    val phase: String,
    val way: String,
    val until: Double?,
    val asksToGoOn: Boolean,
)

data class CheckIn(
    val id: Long,
    val about: String,
    val way: String,
    val whenText: String,
    val isPaused: Boolean,
    val isOnceAWeek: Boolean,
    val next: Double?,
    val waiting: CheckInWaiting?,
)

data class CheckInStart(val chatId: String, val opening: String)

data class RingConditions(
    val isAllowed: Boolean, val isQuietNow: Boolean?, val isInCall: Boolean, val isPhoneSilent: Boolean, val isAnotherRinging: Boolean = false,
    val wasPutOff: Boolean = false,
)

class RingTurn {
    private var ringing: CheckInWaiting? = null
    private var endsAtMs = 0L

    @Synchronized
    fun begin(waiting: CheckInWaiting, endsAtMs: Long) {
        ringing = waiting
        this.endsAtMs = endsAtMs
    }

    @Synchronized
    fun isTakenByAnother(id: Long, nowMs: Long): Boolean = nowMs < endsAtMs && ringing.let { it != null && it.id != id }

    @Synchronized
    fun end(id: Long) {
        if (ringing?.id == id) ringing = null
    }

    @Synchronized
    fun cutShort(nowMs: Long): CheckInWaiting? = ringing.takeIf { nowMs < endsAtMs }.also { ringing = null }

    @Synchronized
    private fun isRinging(id: Long, nowMs: Long): Boolean = nowMs < endsAtMs && ringing?.id == id

    fun cutShortWhen(id: Long, isInCall: () -> Boolean, nowMs: () -> Long, sleep: (Long) -> Unit): CheckInWaiting? {
        while (isRinging(id, nowMs())) {
            if (isInCall()) return cutShort(nowMs())
            sleep(LOOK_FOR_CALL_MS)
        }
        return null
    }

    private companion object {
        const val LOOK_FOR_CALL_MS = 500L
    }
}

enum class CheckInNotice { Ring, Later, Message, Quiet, Nothing }

object CheckIns {
    const val KIND = "check_in"
    const val TITLE = "Check-ins"
    const val HELP = "Chats that Arty starts at a time you picked, with one question. To add or change one, ask in the chat, " +
        "such as \"check in with me every evening at 8\" or \"make check-in 3 a call\"."
    const val EMPTY = "You have no check-ins."
    const val NOT_THERE_YET = "This Arty has no check-ins yet. Update Arty's server first."
    const val RING_SWITCH = "Let Arty ring this phone"
    const val RING_HELP = "For check-ins that come as a voice call. It never rings in your quiet hours, during another call or while the phone is on silent."
    const val NEEDS_NOTIFICATIONS = "Notifications of Arty's own notices are off, so this phone can't ring."
    const val NEEDS_INSTANT = "Instant notifications are off, so this phone can't ring. Switch them on under the speaker button in the chat."
    const val ONCE_A_WEEK = "Once a week for now, because you missed the last three"
    const val START = "start"
    const val SKIP = "skip"
    const val PAUSE = "pause"
    const val RESUME = "resume"
    const val GO_ON = "go-on"
    const val MISSED = "missed"
    const val DECLINED = "declined"
    const val IN_CALL_REPORT_MS = 4 * 60 * 1000L
    const val LATER_MS = 2 * 60 * 1000L
    private const val REPORT_EVERY_MS = 60 * 60 * 1000L
    private const val LONGEST_RING_MS = 45_000L
    private const val TIMEOUT_LEEWAY_MS = 1_000L
    private const val MS_PER_SECOND = 1000
    private const val READY = "ready"
    private const val CALL = "call"
    private const val NOT_FOUND = 404

    fun noticeFor(waiting: CheckInWaiting?, conditions: RingConditions, nowSeconds: Double): CheckInNotice = when {
        waiting == null -> CheckInNotice.Nothing
        waiting.phase != READY || hasRunOut(waiting, nowSeconds) -> CheckInNotice.Quiet
        conditions.isQuietNow == true -> CheckInNotice.Quiet
        conditions.isInCall -> if (conditions.wasPutOff && waiting.way == CALL && conditions.isAllowed) CheckInNotice.Later else CheckInNotice.Quiet
        waiting.way == CALL && conditions.isAllowed && conditions.isQuietNow == false && !conditions.isPhoneSilent ->
            if (conditions.isAnotherRinging) CheckInNotice.Later else CheckInNotice.Ring
        else -> CheckInNotice.Message
    }

    private fun hasRunOut(waiting: CheckInWaiting, nowSeconds: Double): Boolean = waiting.until != null && waiting.until <= nowSeconds

    fun ringMs(waiting: CheckInWaiting, nowSeconds: Double): Long {
        val left = ((waiting.until ?: return LONGEST_RING_MS) - nowSeconds) * MS_PER_SECOND
        return left.toLong().coerceIn(0L, LONGEST_RING_MS)
    }

    fun stepAfterRing(nowMs: Long, endsAtMs: Long): String = if (nowMs >= endsAtMs - TIMEOUT_LEEWAY_MS) MISSED else DECLINED

    fun isReportDue(lastAtMs: Long?, nowMs: Long): Boolean = lastAtMs == null || nowMs - lastAtMs >= REPORT_EVERY_MS

    fun aboutLine(checkIn: CheckIn): String = "I ask about: ${checkIn.about.ifBlank { "how you are" }}"

    fun wayLine(checkIn: CheckIn): String = "It comes as: ${if (checkIn.way == CALL) "a voice call" else "a message"}"

    fun ringNote(isAllowed: Boolean, isBlocked: Boolean, isInstant: Boolean): String? = when {
        !isAllowed -> null
        isBlocked -> NEEDS_NOTIFICATIONS
        !isInstant -> NEEDS_INSTANT
        else -> null
    }

    fun listProblem(error: ArtyException): String = if (error.status == NOT_FOUND) NOT_THERE_YET else error.message ?: Problem.GENERIC
}
