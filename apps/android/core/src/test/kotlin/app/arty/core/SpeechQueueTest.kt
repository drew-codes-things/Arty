package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class SpeechQueueTest {
    private val busyLine = Spoken("I'm reading the results now.", isBusyLine = true)
    private val answer = Spoken("Paris is the capital.")

    @Test
    fun `tapping away a busy line leaves the answer behind it to be said`() {
        val queue = SpeechQueue()
        queue.add("1", busyLine)
        queue.add("2", answer)
        assertEquals(listOf(answer), queue.stop())
        assertNull(queue.stop())
    }

    @Test
    fun `tapping away a busy line with nothing behind it stops no answer`() {
        val queue = SpeechQueue()
        queue.add("1", busyLine)
        assertEquals(emptyList(), queue.stop())
    }

    @Test
    fun `tapping away the answer stops all of it, also when a busy line came before`() {
        val queue = SpeechQueue()
        queue.add("1", busyLine)
        queue.add("2", answer)
        queue.finished("1")
        assertNull(queue.stop())
        queue.add("3", busyLine)
        queue.startOver()
        queue.add("4", answer)
        assertNull(queue.stop())
    }
}
