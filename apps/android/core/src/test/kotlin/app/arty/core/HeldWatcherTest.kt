package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class HeldWatcherTest {
    private class Timer(val delayMs: Long, val work: () -> Unit) : Cancellable {
        var cancelled = false
        override fun cancel() {
            cancelled = true
        }
    }

    private val timers = mutableListOf<Timer>()
    private val shown = mutableListOf<HeldSnapshot>()
    private var reads = 0
    private var nowMs = 1_000_000L
    private var next: () -> List<HeldItem> = { emptyList() }

    private val watcher = HeldWatcher(
        read = { reads++; next() },
        onChange = { shown += it },
        schedule = { delay, work -> Timer(delay, work).also { timers += it } },
        clockMs = { nowMs },
    )

    private val live get() = timers.filterNot { it.cancelled }

    private fun counting(left: Double = 8.0) = HeldItem("a1", "email_send", "send", "Email to Robin", "counting", left)

    private fun fireNext(afterMs: Long = 0) {
        nowMs += afterMs
        live.single().let { it.cancel(); it.work() }
    }

    @Test
    fun `nothing polls with no turn and nothing held`() {
        watcher.setTurnActive(false)
        assertEquals(1, reads)
        assertTrue(live.isEmpty())
    }

    @Test
    fun `a long turn is polled slowly`() {
        watcher.setTurnActive(true)
        assertEquals(5_000L, live.single().delayMs)
        fireNext()
        assertEquals(2, reads)
        assertEquals(5_000L, live.single().delayMs)
    }

    @Test
    fun `holds poll every second even after the turn ends`() {
        next = { listOf(counting()) }
        watcher.setTurnActive(true)
        assertEquals(1_000L, live.single().delayMs)
        watcher.setTurnActive(false)
        assertEquals(1_000L, live.single().delayMs)
        assertEquals(listOf("a1"), shown.last().items.map { it.id })
    }

    @Test
    fun `polling goes back to slow when the holds are gone during a turn`() {
        next = { listOf(counting()) }
        watcher.setTurnActive(true)
        next = { emptyList() }
        fireNext()
        assertEquals(5_000L, live.single().delayMs)
    }

    @Test
    fun `polling stops once the holds are gone and the turn is over`() {
        next = { listOf(counting()) }
        watcher.setTurnActive(false)
        assertEquals(1, live.size)
        next = { emptyList() }
        fireNext()
        assertTrue(live.isEmpty())
        assertTrue(shown.last().items.isEmpty())
    }

    @Test
    fun `going to the background stops polling and returning reads once`() {
        next = { listOf(counting()) }
        watcher.setTurnActive(true)
        watcher.setForeground(false)
        assertTrue(live.isEmpty())
        val readsInBackground = reads
        watcher.setTurnActive(false)
        assertEquals(readsInBackground, reads)
        assertTrue(live.isEmpty())
        watcher.setForeground(true)
        assertEquals(readsInBackground + 1, reads)
        assertEquals(1_000L, live.single().delayMs)
    }

    @Test
    fun `only holds that can be stopped keep the poll going`() {
        next = { listOf(counting().copy(state = "done", secondsLeft = null)) }
        watcher.setTurnActive(false)
        assertTrue(live.isEmpty())
        assertTrue(shown.last().items.isEmpty())
    }

    @Test
    fun `a brain without the route is asked once and then left alone`() {
        next = { throw ArtyException(404, "not found") }
        watcher.setTurnActive(true)
        assertTrue(live.isEmpty())
        watcher.setTurnActive(true)
        assertEquals(1, reads)
    }

    @Test
    fun `one failed poll keeps the bar and retries`() {
        next = { listOf(counting(9.0)) }
        watcher.setTurnActive(false)
        next = { throw ArtyException(0, "offline") }
        fireNext(afterMs = 1_000)
        assertEquals(listOf("a1"), shown.last().items.map { it.id })
        assertEquals(2_000L, live.single().delayMs)
    }

    @Test
    fun `retries back off up to five seconds`() {
        next = { listOf(counting(60.0)) }
        watcher.setTurnActive(false)
        next = { throw ArtyException(0, "offline") }
        val delays = (1..5).map { fireNext(afterMs = 500); live.single().delayMs }
        assertEquals(listOf(2_000L, 4_000L, 5_000L, 5_000L, 5_000L), delays)
    }

    @Test
    fun `the bar goes only after the countdown and a grace period have passed`() {
        next = { listOf(counting(9.0)) }
        watcher.setTurnActive(false)
        next = { throw ArtyException(0, "offline") }
        fireNext(afterMs = 10_000)
        assertEquals(1, shown.last().items.size)
        fireNext(afterMs = 4_000)
        assertTrue(shown.last().items.isEmpty())
        assertTrue(live.isEmpty())
    }

    @Test
    fun `a good read after failures goes back to the fast poll`() {
        next = { listOf(counting(30.0)) }
        watcher.setTurnActive(false)
        next = { throw ArtyException(0, "offline") }
        fireNext(afterMs = 1_000)
        fireNext(afterMs = 2_000)
        next = { listOf(counting(26.0)) }
        fireNext(afterMs = 1_000)
        assertEquals(1_000L, live.single().delayMs)
    }

    @Test
    fun `the snapshot records when the list was read`() {
        next = { listOf(counting(9.0)) }
        watcher.setTurnActive(false)
        assertEquals(1_000_000L, shown.last().receivedAtMs)
        nowMs += 3_000
        next = { listOf(counting(6.0)) }
        fireNext()
        assertEquals(1_003_000L, shown.last().receivedAtMs)
    }

    @Test
    fun `leaving the app empties the bar and returning reads before showing it again`() {
        next = { listOf(counting(30.0)) }
        watcher.setTurnActive(false)
        watcher.setForeground(false)
        assertTrue(shown.last().items.isEmpty())
        next = { listOf(counting(20.0)) }
        val before = shown.size
        watcher.setForeground(true)
        assertEquals(listOf(20.0), shown.drop(before).last().items.map { it.secondsLeft })
        assertTrue(shown.drop(before).all { it.items.isNotEmpty() })
    }

    @Test
    fun `a brain that had no held route is tried again when the app returns`() {
        next = { throw ArtyException(404, "not found") }
        watcher.setTurnActive(true)
        assertEquals(1, reads)
        watcher.setForeground(false)
        next = { listOf(counting()) }
        watcher.setForeground(true)
        assertEquals(2, reads)
        assertEquals(1_000L, live.single().delayMs)
    }

    @Test
    fun `the delay policy`() {
        assertEquals(1_000L, HeldWatcher.nextDelayMs(anyHeld = true, turnActive = true))
        assertEquals(1_000L, HeldWatcher.nextDelayMs(anyHeld = true, turnActive = false))
        assertEquals(5_000L, HeldWatcher.nextDelayMs(anyHeld = false, turnActive = true))
        assertNull(HeldWatcher.nextDelayMs(anyHeld = false, turnActive = false))
        assertEquals(2_000L, HeldWatcher.nextDelayMs(anyHeld = true, turnActive = false, failures = 1))
        assertEquals(5_000L, HeldWatcher.nextDelayMs(anyHeld = true, turnActive = false, failures = 9))
    }
}
