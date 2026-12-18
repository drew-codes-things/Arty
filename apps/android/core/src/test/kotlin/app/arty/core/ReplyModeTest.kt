package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ReplyModeTest {
    @Test
    fun `a phone that never chose starts on Instant`() {
        assertEquals(ReplyMode.INSTANT, ReplyMode.stored(null))
    }

    @Test
    fun `a stored choice comes back as it was saved`() {
        ReplyMode.entries.forEach { assertEquals(it, ReplyMode.stored(it.stored)) }
    }

    @Test
    fun `an unreadable stored value falls back to Instant`() {
        listOf("", "thinking", "FAST", "true").forEach { assertEquals(ReplyMode.INSTANT, ReplyMode.stored(it)) }
    }

    @Test
    fun `only Thinking asks the brain to think`() {
        assertEquals(listOf(false, true), listOf(ReplyMode.INSTANT, ReplyMode.THINKING).map { it.thinks })
    }

    @Test
    fun `a call turn always answers as Instant whatever was chosen`() {
        ReplyMode.entries.forEach { assertEquals(ReplyMode.INSTANT, ReplyMode.forTurn(it, inCall = true)) }
    }

    @Test
    fun `a typed turn keeps the chosen mode`() {
        ReplyMode.entries.forEach { assertEquals(it, ReplyMode.forTurn(it, inCall = false)) }
    }

    @Test
    fun `the two options are labelled Instant and Thinking and described for screen readers`() {
        assertEquals(listOf("Instant", "Thinking"), ReplyMode.entries.map { it.label })
        ReplyMode.entries.forEach { assertTrue(it.description.startsWith(it.label) && it.description.length > it.label.length) }
    }

    private val listed = listOf(
        ModelOption("Arty", "Arty", canThink = true),
        ModelOption("remote/x", "Remote", canThink = false),
        ModelOption("auto", "Arty Auto"),
    )

    @Test
    fun `only a model the brain says cannot think makes Thinking unavailable`() {
        assertEquals(listOf(true, false, true, true), listOf("Arty", "remote/x", "auto", "missing").map { ReplyMode.thinkingAvailable(listed, it) })
    }

    @Test
    fun `unavailable Thinking shows as Instant and the stored choice is untouched`() {
        assertEquals(ReplyMode.INSTANT, ReplyMode.shown(ReplyMode.THINKING, available = false))
        assertEquals(ReplyMode.THINKING, ReplyMode.shown(ReplyMode.THINKING, available = true))
        assertEquals(ReplyMode.THINKING, ReplyMode.stored(ReplyMode.THINKING.stored))
    }

    @Test
    fun `a reply that did not think after Thinking was asked is flagged`() {
        assertTrue(TurnReport(thinkingUsed = false, thinkingAsked = true).thinkingNotUsed)
        assertEquals(false, TurnReport(thinkingUsed = true, thinkingAsked = true).thinkingNotUsed)
        assertEquals(false, TurnReport(thinkingUsed = false, thinkingAsked = false).thinkingNotUsed)
        assertEquals(false, TurnReport().thinkingNotUsed)
    }
}
