package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class SpokenTurnTest {
    private val searching = BusyLine(1, "The search is done, I'm reading the results now.")

    private fun running(line: BusyLine?, partial: String? = null) =
        ChatJob(id = "a", status = "running", answer = null, toolsUsed = emptyList(), error = null, partial = partial, busyLine = line)

    @Test
    fun `a busy line is said once, in silence`() {
        val turn = SpokenTurn()
        assertEquals(searching, turn.lineToSay(running(searching), isReadAloud = true, isSpeaking = false))
        assertNull(turn.lineToSay(running(searching), isReadAloud = true, isSpeaking = false))
        val next = BusyLine(2, "I've read two of the pages.")
        assertEquals(next, turn.lineToSay(running(next), isReadAloud = true, isSpeaking = false))
    }

    @Test
    fun `a busy line waits while something is being said and is dropped when the server takes it back`() {
        val turn = SpokenTurn()
        assertNull(turn.lineToSay(running(searching), isReadAloud = true, isSpeaking = true))
        assertEquals(searching, turn.lineToSay(running(searching), isReadAloud = true, isSpeaking = false))
        assertNull(turn.lineToSay(running(null), isReadAloud = true, isSpeaking = false))
    }

    @Test
    fun `no busy line once any words of the reply came, the quick first ones included`() {
        val turn = SpokenTurn()
        assertNull(turn.lineToSay(running(searching, partial = "Let me look that up."), isReadAloud = true, isSpeaking = false))
        assertNull(turn.lineToSay(running(searching), isReadAloud = true, isSpeaking = false))
    }

    @Test
    fun `no busy line when the reply is not read aloud or is finished`() {
        val turn = SpokenTurn()
        assertNull(turn.lineToSay(running(searching), isReadAloud = false, isSpeaking = false))
        assertNull(turn.lineToSay(running(searching).copy(status = "done", answer = "Paris."), isReadAloud = true, isSpeaking = false))
    }

    @Test
    fun `the call shows what is being said now, not the reply before`() {
        assertEquals("Let me look.", SpokenTurn.caption(isThinking = true, "Let me look.", null, "Paris."))
        assertEquals("Still reading.", SpokenTurn.caption(isThinking = true, null, "Still reading.", "Paris."))
        assertEquals("Paris.", SpokenTurn.caption(isThinking = false, null, null, "Paris."))
    }

    @Test
    fun `a spoken turn is asked for often until its first words are there`() {
        val turn = SpokenTurn()
        assertEquals(SpokenTurn.FIRST_WORDS_POLL_MS, turn.pollMs(isReadAloud = true))
        assertEquals(SpokenTurn.POLL_MS, turn.pollMs(isReadAloud = false))
        turn.lineToSay(running(null, partial = "Let me look that up."), isReadAloud = true, isSpeaking = false)
        assertEquals(SpokenTurn.POLL_MS, turn.pollMs(isReadAloud = true))
    }
}
