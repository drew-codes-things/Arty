package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ScreenReadingsTest {
    private val app = AppFacts("org.example.mail", "Mail")
    private val archive = ScreenStep(ScreenStep.Kind.TAP, "Archive", place = 4)

    private fun list(vararg mails: String) = ScreenSeen(setOf(app.packageName), mails.map { ScreenField(ScreenField.Role.BUTTON, it) }, title = "Inbox")

    private fun report(screen: ScreenSeen?) = ScreenReport(app, 0, 0, null, emptyList(), shown = screen)

    private fun card(reading: ScreenReading) = ScreenPlan("Mail", listOf(archive), reading.number)

    @Test
    fun `a card goes with its own reading and dies with the next one`() {
        val readings = ScreenReadings()
        val first = assertNotNull(readings.keep(report(list("Garden show")), "chat", 1000))
        assertEquals(first, readings.of(card(first), "chat", 2000))
        val second = assertNotNull(readings.keep(report(list("Trip photos")), "chat", 3000))
        assertNotEquals(first.number, second.number)
        assertNull(readings.of(card(first), "chat", 4000))
        assertEquals(second, readings.of(card(second), "chat", 4000))
    }

    @Test
    fun `a reading that shows nothing ends the older card too`() {
        val readings = ScreenReadings()
        val first = assertNotNull(readings.keep(report(list("Garden show")), "chat", 1000))
        assertNull(readings.keep(report(null), "chat", 2000))
        assertNull(readings.of(card(first), "chat", 3000))
    }

    @Test
    fun `a card lasts five minutes`() {
        val readings = ScreenReadings()
        val reading = assertNotNull(readings.keep(report(list("Garden show")), "chat", 1000))
        assertEquals(reading, readings.of(card(reading), "chat", 300_999))
        assertNull(readings.of(card(reading), "chat", 301_000))
    }

    @Test
    fun `a card from before the app was started again finds no reading, not even one with new numbers`() {
        val before = assertNotNull(ScreenReadings().keep(report(list("Garden show")), "chat", 1000))
        val restarted = ScreenReadings()
        assertNull(restarted.of(card(before), "chat", 2000))
        val after = assertNotNull(restarted.keep(report(list("Trip photos")), "chat", 3000))
        assertNotEquals(before.number, after.number)
        assertNull(restarted.of(card(before), "chat", 4000))
    }

    @Test
    fun `a card belongs to one chat, needs a number and is good for one Allow`() {
        val readings = ScreenReadings()
        val reading = assertNotNull(readings.keep(report(list("Garden show")), "chat", 1000))
        assertNull(readings.of(card(reading), "another chat", 2000))
        assertNull(readings.of(ScreenPlan("Mail", listOf(archive)), "chat", 2000))
        assertEquals(reading, readings.useUp(card(reading), "chat", 2000))
        assertNull(readings.useUp(card(reading), "chat", 2001))
        assertNull(readings.of(card(reading), "chat", 2001))
    }

    @Test
    fun `a used card can't be used again, and is used up by the wrong app too`() {
        val readings = ScreenReadings()
        val reading = assertNotNull(readings.keep(report(list("Garden show")), "chat", 1000))
        assertEquals(reading.screen, assertNotNull(readings.useFor(card(reading), app.packageName, "chat", 2000)).shownBefore)
        assertNull(readings.useFor(card(reading), app.packageName, "chat", 2001))
        val second = assertNotNull(readings.keep(report(list("Garden show")), "chat", 3000))
        assertNull(readings.useFor(card(second), "org.example.other", "chat", 4000))
        assertNull(readings.useFor(card(second), app.packageName, "chat", 4001))
    }

    @Test
    fun `a card that only reads needs no earlier reading`() {
        assertNull(assertNotNull(ScreenReadings().useFor(ScreenPlan("Mail", emptyList()), app.packageName, "chat", 1000)).shownBefore)
    }

    @Test
    fun `forgetting leaves neither the reading nor the words of it`() {
        val readings = ScreenReadings()
        val reading = assertNotNull(readings.keep(report(list("Garden show")), "chat", 1000))
        readings.keepNote("turn", "Garden show")
        assertEquals(listOf("Garden show", "", ""), listOf(readings.noteOf("turn"), readings.noteOf("another turn"), readings.noteOf(null)))
        readings.forget()
        assertNull(readings.of(card(reading), "chat", 1001))
        assertEquals("", readings.noteOf("turn"))
        assertNotEquals(reading.number, assertNotNull(readings.keep(report(list("Garden show")), "chat", 2000)).number)
    }

    @Test
    fun `the list for Arty carries the number`() {
        assertTrue("App: Mail (org.example.mail)\nReading: 7\n" in report(list("Garden show")).copy(lines = listOf("1. button \"a\"")).note(7))
    }
}
