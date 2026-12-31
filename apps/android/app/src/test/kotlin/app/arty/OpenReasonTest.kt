package app.arty

import app.arty.core.Ratings
import app.arty.data.MessageIdentity
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class OpenReasonTest {
    private val reply = MessageIdentity("assistant", 5, "It is Tuesday.")
    private val asked = RatingReason("chat-1", reply, "It is Tuesday.", "what day is it", Ratings.DOWN)
    private val open = OpenReason().apply { ask(asked) }

    @Test
    fun `it is asked under its own reply in its own chat, nowhere else`() {
        assertEquals(asked, open.under("chat-1", reply))
        assertNull(open.under("chat-2", reply))
        assertNull(open.under("chat-1", reply.copy(time = 6)))
        assertNull(open.under("chat-1", null))
    }

    @Test
    fun `it is no longer than the brain takes`() {
        open.type("x".repeat(Ratings.MAX_REASON_CHARS + 1))
        assertEquals("x".repeat(Ratings.MAX_REASON_CHARS), open.typed)
    }

    @Test
    fun `it is gone once it was answered, and a newer one stays`() {
        open.type("Monday")
        open.closeAfter(asked.copy(rating = Ratings.UP))
        assertEquals("Monday", open.typed)
        open.closeAfter(asked)
        assertNull(open.under("chat-1", reply))
        assertEquals("", open.typed)
    }

    @Test
    fun `words typed for one reply do not turn up under the next`() {
        open.type("Monday")
        open.ask(asked.copy(target = reply.copy(time = 9)))
        assertEquals("", open.typed)
    }
}
