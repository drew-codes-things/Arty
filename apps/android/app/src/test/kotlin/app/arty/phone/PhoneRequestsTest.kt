package app.arty.phone

import app.arty.core.PhoneAction
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue

class PhoneRequestsTest {
    private val text = PhoneAction(PhoneAction.TEXT, who = "Sam", body = "On my way")
    private val sam = Contact("Sam", "01000 1")
    private val requests = PhoneRequests()

    private fun source(name: String) = File("src/main/kotlin/app/arty/$name").readText()

    @Test
    fun `a card takes the place of its request and stays with what was chosen until it is done`() {
        requests.take(text)
        requests.showCard(text)
        assertNull(requests.request)
        val asked = checkNotNull(requests.card)
        asked.contact = sam
        assertSame(asked, requests.card)
        assertEquals(text to sam, asked.action to asked.contact)
        requests.cardDone()
        assertNull(requests.card)
    }

    @Test
    fun `a new card for the same words starts with nothing chosen`() {
        requests.showCard(text)
        requests.card?.contact = sam
        requests.cardDone()
        requests.showCard(text)
        assertNull(requests.card?.contact)
    }

    private val callSam = PhoneAction(PhoneAction.CALL, who = "Sam")
    private val callAlex = PhoneAction(PhoneAction.CALL, who = "Alex")

    @Test
    fun `a second request doesn't take the place of the first, and both notes say which one wasn't started`() {
        assertNull(requests.take(callSam))
        assertNull(requests.note)
        val said = requests.take(callAlex)
        assertEquals("Not started, as this comes first: Call Alex. The button for it is under its reply.", said)
        assertEquals(said, requests.note)
        assertEquals(callSam, requests.request)
        assertTrue("Call Alex, Text Sam." in requests.take(text).orEmpty())
    }

    @Test
    fun `the same request again is the one already asked for, and nothing waits to be dialled after it`() {
        requests.take(callSam)
        assertNull(requests.take(callSam))
        assertNull(requests.note)
        requests.take(callAlex)
        requests.handled()
        assertNull(requests.request)
        assertNull(requests.note)
        assertNull(requests.take(callAlex))
        assertEquals(callAlex, requests.request)
    }

    @Test
    fun `an open card is not replaced either, and keeps the note until it is done`() {
        requests.take(text)
        requests.take(callAlex)
        requests.showCard(text)
        val asked = requests.card
        assertTrue("Call Alex" in requests.note.orEmpty())
        assertNull(requests.take(text))
        assertTrue("Call Sam" in requests.take(callSam).orEmpty())
        assertSame(asked, requests.card)
        assertNull(requests.request)
        requests.cardDone()
        assertNull(requests.note)
        assertNull(requests.take(callSam))
    }

    @Test
    fun `what wasn't started is said in a notice and on the open question`() {
        val model = source("ArtyViewModel.kt")
        assertTrue("phoneRequests.take(action)?.let { notice = it }" in model)
        assertEquals(1, Regex("""phoneRequests\.take\(""").findAll(model).count())
        assertEquals(2, Regex("""startOnThePhone\(action\)|let\(::startOnThePhone\)""").findAll(model.replace("fun startOnThePhone(action:", "")).count())
        val actions = source("phone/PhoneActions.kt")
        assertTrue("NotStarted(requests.note)" in actions.substringAfter("choices.forEach").substringBefore("confirmButton = "))
        assertTrue("NotStarted(notStarted)" in actions.substringAfter("fun AllowCardDialog("))
    }

    @Test
    fun `the note has the same room before and after it comes, so nothing that can be tapped moves`() {
        val actions = source("phone/PhoneActions.kt")
        val note = actions.substringAfter("private fun NotStarted(").substringBefore("\n}\n")
        val room = "Box(Modifier.fillMaxWidth().height(with(LocalDensity.current) { NOTE_ROOM.toDp() })) {"
        assertTrue(room in note)
        assertTrue(note.indexOf(room) < note.indexOf("if (note != null)"))
        assertEquals(1, Regex("""\bif \(""").findAll(note).count())
        val uses = actions.lines().map(String::trim).filter { it.startsWith("NotStarted(") || "-> NotStarted(" in it || ") NotStarted(" in it }
        assertEquals(listOf("NotStarted(requests.note)", "NotStarted(notStarted)"), uses)
    }

    @Test
    fun `a screen can be allowed only once the end of its card was seen`() {
        val card = source("phone/PhoneActions.kt").substringAfter("fun AllowCardDialog(").substringBefore("\n}\n")
        for (wire in listOf(
            "var hasSeenTheEnd by remember(asked) { mutableStateOf(false) }\n", "{ if (hold.ready && !scroll.canScrollForward) hasSeenTheEnd = true }\n",
            "PhoneAction.SCREEN -> card.mayBeAllowed && hasSeenTheEnd\n",
        )) assertTrue(wire in card, wire)
        assertEquals(1, Regex("hasSeenTheEnd = ").findAll(card).count())
    }

    @Test
    fun `a reading that is used up asks for a new look, and work that starts belongs to its chat`() {
        val work = source("ArtyViewModel.kt").substringAfter("fun workScreen(").substringBefore("\n    }\n")
        val withoutAReading = work.substringAfter("if (card == null) {").substringBefore("}")
        assertEquals(listOf("askToLookAgain(plan)", "return@startWork null"), withoutAReading.trim().lines().map(String::trim))
        val started = work.substringAfter("return@startWork null")
        assertTrue(started.indexOf("screenChatId = chatId\n") in 0 until started.indexOf("ScreenService.start("))
    }

    @Test
    fun `the open card and its choices are kept outside the page, so a turned phone shows them again`() {
        assertTrue("\n    val phoneRequests = PhoneRequests()\n" in source("ArtyViewModel.kt"))
        assertTrue("PhoneActionHandler(vm.phoneRequests, " in source("MainActivity.kt"))
        val actions = source("phone/PhoneActions.kt")
        assertTrue("requests.card?.let { asked -> AllowCardDialog(asked, requests.note, onDone = requests::cardDone," in actions)
        val card = actions.substringAfter("fun AllowCardDialog(").substringBefore("\n}\n")
        for (wire in listOf("val contact = asked.contact\n", "?.let { asked.contact = it }\n", "{ asked.contact = found }", "card.choose(found).also { asked.app = card.app }", "chosenBefore = asked.app)", "rememberAnswerHold(asked)")) {
            assertTrue(wire in card, wire)
        }
        assertFalse("rememberSaveable" in card)
    }

    @Test
    fun `a turn while the app is checked once more leaves the reading for the card that comes back`() {
        val work = source("ArtyViewModel.kt").substringAfter("fun workScreen(").substringBefore("\n    }\n")
        assertTrue(work.indexOf("startWork(") in 0 until work.indexOf("screenReadings.useFor("))
        assertTrue(work.indexOf("val chatId = current.id") in 0 until work.indexOf("startWork("))
        assertTrue(work.indexOf("if (card == null) {") in 0 until work.indexOf("ScreenService.start("))
    }
}
