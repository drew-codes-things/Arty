package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class CheckInsTest {
    private val now = 1_000.0
    private val call = CheckInWaiting(3, "Your check-in is ready", 990.0, "ready", "call", 2_800.0, asksToGoOn = false)
    private val fine = RingConditions(isAllowed = true, isQuietNow = false, isInCall = false, isPhoneSilent = false)

    private fun notice(waiting: CheckInWaiting?, conditions: RingConditions = fine) = CheckIns.noticeFor(waiting, conditions, now)

    @Test
    fun `a call rings where the person allowed it and comes as a message where not`() {
        assertEquals(CheckInNotice.Ring, notice(call))
        assertEquals(CheckInNotice.Message, notice(call, fine.copy(isAllowed = false)))
        assertEquals(CheckInNotice.Message, notice(call.copy(way = "message")))
    }

    @Test
    fun `nothing rings or sounds in the server's quiet hours`() {
        assertEquals(CheckInNotice.Quiet, notice(call, fine.copy(isQuietNow = true)))
        assertEquals(CheckInNotice.Quiet, notice(call.copy(way = "message"), fine.copy(isQuietNow = true)))
    }

    @Test
    fun `it does not ring when the quiet hours could not be read`() {
        assertEquals(CheckInNotice.Message, notice(call, fine.copy(isQuietNow = null)))
    }

    @Test
    fun `it never rings or sounds over another call`() {
        assertEquals(CheckInNotice.Quiet, notice(call, fine.copy(isInCall = true)))
        assertEquals(CheckInNotice.Quiet, notice(call.copy(way = "message"), fine.copy(isInCall = true)))
    }

    @Test
    fun `of two calls due together one rings and the other comes later, not as missed`() {
        val turn = RingTurn()
        val second = call.copy(id = 4)
        fun noticeAt(waiting: CheckInWaiting, nowMs: Long) = notice(waiting, fine.copy(isAnotherRinging = turn.isTakenByAnother(waiting.id, nowMs)))
        assertEquals(CheckInNotice.Ring, noticeAt(call, 0))
        turn.begin(call, endsAtMs = 45_000)
        assertEquals(CheckInNotice.Later, noticeAt(second, 1))
        assertEquals(CheckInNotice.Ring, noticeAt(call, 1))
        assertEquals(CheckInNotice.Ring, noticeAt(second, 45_000))
        turn.end(second.id)
        assertEquals(CheckInNotice.Later, noticeAt(second, 2))
        turn.end(call.id)
        assertEquals(CheckInNotice.Ring, noticeAt(second, 2))
    }

    @Test
    fun `a ring is cut short once, and only while it rings`() {
        val turn = RingTurn()
        turn.begin(call, endsAtMs = 45_000)
        assertEquals(call, turn.cutShort(10))
        assertNull(turn.cutShort(10))
        turn.begin(call, endsAtMs = 45_000)
        assertNull(turn.cutShort(45_000))
    }

    @Test
    fun `a phone call that starts during a ring cuts it short, and nothing else does`() {
        val turn = RingTurn()
        var nowMs = 0L
        fun cutWhen(isInCall: () -> Boolean) = turn.cutShortWhen(call.id, isInCall, { nowMs }) { nowMs += it }
        turn.begin(call, endsAtMs = 45_000)
        assertEquals(call, cutWhen { nowMs >= 3_000 })
        assertEquals(3_000L, nowMs)
        assertFalse(turn.isTakenByAnother(4, nowMs))
        turn.begin(call, endsAtMs = 45_000)
        assertNull(cutWhen { false })
        assertEquals(45_000L, nowMs)
        nowMs = 0
        turn.begin(call, endsAtMs = 45_000)
        turn.end(call.id)
        assertNull(cutWhen { true })
    }

    @Test
    fun `one that was put off is put off again while a call goes on, until its time runs out`() {
        val talking = fine.copy(isInCall = true, wasPutOff = true)
        assertEquals(CheckInNotice.Later, notice(call, talking))
        assertEquals(CheckInNotice.Ring, notice(call, talking.copy(isInCall = false)))
        assertEquals(CheckInNotice.Quiet, notice(call, talking.copy(isQuietNow = true)))
        assertEquals(CheckInNotice.Quiet, notice(call, talking.copy(isAllowed = false)))
        assertEquals(CheckInNotice.Quiet, notice(call.copy(until = 999.0), talking))
        assertEquals(CheckInNotice.Quiet, notice(call.copy(way = "message"), talking))
    }

    @Test
    fun `later is after the other ring, and twice within the shortest time a check-in waits`() {
        assertTrue(CheckIns.LATER_MS > CheckIns.ringMs(call.copy(until = null), now))
        assertTrue(CheckIns.LATER_MS * 2 < 5 * 60 * 1000)
    }

    @Test
    fun `it does not ring on a phone set to silent`() {
        assertEquals(CheckInNotice.Message, notice(call, fine.copy(isPhoneSilent = true)))
    }

    @Test
    fun `a past-due one is quiet, one whose time ran out too, and a gone one shows nothing`() {
        assertEquals(CheckInNotice.Quiet, notice(call.copy(phase = "past_due", until = null)))
        assertEquals(CheckInNotice.Quiet, notice(call.copy(until = 999.0)))
        assertEquals(CheckInNotice.Nothing, notice(null))
    }

    @Test
    fun `it rings for under a minute and never past the server's end`() {
        assertEquals(45_000L, CheckIns.ringMs(call, now))
        assertEquals(10_000L, CheckIns.ringMs(call.copy(until = 1_010.0), now))
    }

    @Test
    fun `a ring swiped away was declined and one that ran out was missed`() {
        assertEquals("declined", CheckIns.stepAfterRing(nowMs = 10_000, endsAtMs = 45_000))
        assertEquals("missed", CheckIns.stepAfterRing(nowMs = 45_010, endsAtMs = 45_000))
        assertEquals("missed", CheckIns.stepAfterRing(nowMs = 44_900, endsAtMs = 45_000))
    }

    @Test
    fun `the app says again that it can ring once an hour, and in a call every few minutes`() {
        assertEquals(true, CheckIns.isReportDue(lastAtMs = null, nowMs = 5))
        assertEquals(false, CheckIns.isReportDue(lastAtMs = 0, nowMs = 3_599_999))
        assertEquals(true, CheckIns.isReportDue(lastAtMs = 0, nowMs = 3_600_000))
        assertEquals(true, CheckIns.IN_CALL_REPORT_MS < 5 * 60 * 1000)
    }

    @Test
    fun `a card says what it asks about and how it comes`() {
        val checkIn = CheckIn(3, "", "call", "every day at 20:00", isPaused = false, isOnceAWeek = true, next = 5_000.0, waiting = null)
        assertEquals("I ask about: how you are", CheckIns.aboutLine(checkIn))
        assertEquals("I ask about: my knee", CheckIns.aboutLine(checkIn.copy(about = "my knee")))
        assertEquals("It comes as: a voice call", CheckIns.wayLine(checkIn))
        assertEquals("It comes as: a message", CheckIns.wayLine(checkIn.copy(way = "message")))
    }

    @Test
    fun `the ring switch says what else it needs`() {
        assertNull(CheckIns.ringNote(isAllowed = false, isBlocked = true, isInstant = false))
        assertNull(CheckIns.ringNote(isAllowed = true, isBlocked = false, isInstant = true))
        assertEquals(CheckIns.NEEDS_NOTIFICATIONS, CheckIns.ringNote(isAllowed = true, isBlocked = true, isInstant = true))
        assertEquals(CheckIns.NEEDS_INSTANT, CheckIns.ringNote(isAllowed = true, isBlocked = false, isInstant = false))
    }

    @Test
    fun `an older server is named instead of a bare not found`() {
        assertEquals(CheckIns.NOT_THERE_YET, CheckIns.listProblem(ArtyException(404, "not found", fromBrain = true)))
    }
}
