package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class SignRoomTest {
    private var now = 0L
    private val timers = mutableListOf<Pair<Long, () -> Unit>>()
    private val taken = mutableListOf<Boolean>()
    private val room = SignRoom(
        schedule = { delayMs, work -> (now + delayMs to work).let { timer -> timers += timer; Cancellable { timers -= timer } } },
        onChange = { taken += it },
    )

    private fun pass(milliseconds: Long) {
        now += milliseconds
        val due = timers.filter { it.first <= now }
        timers -= due.toSet()
        due.forEach { it.second() }
    }

    @Test
    fun `the room of the sign stays empty a moment after Stop, so nothing slides under the finger`() {
        room.show(true)
        room.show(false)
        assertEquals(listOf(true), taken)
        pass(SignRoom.KEPT_MS - 1)
        assertEquals(listOf(true), taken)
        pass(1)
        assertEquals(listOf(true, false), taken)
    }

    @Test
    fun `the moment is longer than the pause of a new question`() = assertTrue(SignRoom.KEPT_MS > AnswerGuard.PAUSE_MILLIS)

    @Test
    fun `a new start within the moment keeps the room`() {
        room.show(true)
        room.show(false)
        pass(SignRoom.KEPT_MS / 2)
        room.show(true)
        pass(SignRoom.KEPT_MS * 2)
        assertTrue(taken.all { it })
    }

    @Test
    fun `the time ticking on the sign changes nothing`() {
        repeat(3) { room.show(true) }
        assertEquals(listOf(true), taken)
        repeat(3) { room.show(false) }
        assertEquals(1, timers.size)
    }

    @Test
    fun `without a sign there is no room`() {
        room.show(false)
        assertTrue(taken.isEmpty())
        assertTrue(timers.isEmpty())
    }

    @Test
    fun `the room stays two seconds, twice the pause of a new question`() {
        assertEquals(2 * AnswerGuard.PAUSE_MILLIS, SignRoom.KEPT_MS)
    }

    @Test
    fun `the empty room is as high as the sign was, and menus stay below the sign only while it is up`() {
        room.show(true)
        room.measured(180)
        assertEquals(180 to 0, room.signBottom to room.emptyHeight)
        room.show(false)
        assertEquals(0 to 180, room.signBottom to room.emptyHeight)
    }

    @Test
    fun `closing the app gives the room back once and at once`() {
        room.show(true)
        room.show(false)
        room.clear()
        assertEquals(listOf(true, false), taken)
        pass(SignRoom.KEPT_MS)
        assertEquals(listOf(true, false), taken)
        room.show(true)
        assertEquals(true, taken.last())
    }
}
