package app.arty.phone

import app.arty.core.PhoneAction
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.job
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class PhoneDeskTest {
    private val callSam = PhoneAction(PhoneAction.CALL, who = "sam")
    private val callAlex = PhoneAction(PhoneAction.CALL, who = "alex")
    private val callANumber = PhoneAction(PhoneAction.CALL, who = "01000 12345")
    private val text = PhoneAction(PhoneAction.TEXT, who = "sam", body = "On my way")
    private val alarm = PhoneAction(PhoneAction.ALARM, hour = 7)
    private val samuel = Contact("Samuel", "01000 2")
    private val samira = Contact("Samira", "01000 3")
    private val requests = PhoneRequests()
    private val phone = Phone()

    private inner class Phone : PhoneWays {
        var isAllowed = true
        var hasCamera = false
        var hasDialler = true
        var contacts: (String) -> List<Contact> = { listOf(samuel, samira) }
        var questions = 0
        val opened = mutableListOf<Pair<PhoneAction, String>>()
        val openRequests = mutableListOf<PhoneAction?>()
        val said = mutableListOf<String>()
        val lookedUp = mutableListOf<String>()
        override fun mayReadContacts() = isAllowed
        override fun isCameraOn() = hasCamera
        override fun askForContacts() {
            questions++
        }

        override fun find(who: String): List<Contact> = synchronized(lookedUp) { lookedUp += who }.let { contacts(who) }
        override fun open(action: PhoneAction, number: String): Boolean {
            opened += action to number
            openRequests += requests.request
            return hasDialler
        }

        override fun say(notice: String) {
            said += notice
        }
    }

    private fun at(desk: suspend CoroutineScope.(PhoneDesk) -> Unit) = runBlocking { desk(PhoneDesk(requests, phone, this, LONG_MS)) }

    private suspend fun CoroutineScope.settled(step: () -> Unit) {
        step()
        coroutineContext.job.children.forEach { it.join() }
    }

    @Test
    fun `several matches are offered, and the one chosen is opened once with its number`() = at { desk ->
        requests.take(callSam)
        settled(desk::start)
        assertEquals(listOf(samuel, samira), desk.choices)
        assertEquals(callSam, requests.request)
        assertEquals(0, phone.opened.size)
        desk.choose(samira)
        desk.choose(samuel)
        assertEquals(listOf(callSam to samira.number), phone.opened)
        assertEquals(listOf<PhoneAction?>(null), phone.openRequests)
        assertEquals(emptyList(), desk.choices)
        assertEquals(emptyList(), phone.said)
    }

    @Test
    fun `choices put away dial nobody and leave room for the next request`() = at { desk ->
        requests.take(callSam)
        settled(desk::start)
        desk.putAway()
        assertNull(requests.request)
        assertEquals(emptyList(), desk.choices)
        desk.choose(samuel)
        assertEquals(0, phone.opened.size)
        assertNull(requests.take(callAlex))
    }

    @Test
    fun `the same call asked for again after it was put away is looked up anew`() = at { desk ->
        requests.take(callSam)
        settled(desk::start)
        desk.putAway()
        requests.take(callSam)
        assertEquals(emptyList(), desk.choices)
        settled(desk::start)
        assertEquals(listOf(samuel, samira), desk.choices)
        assertEquals(listOf("sam", "sam"), phone.lookedUp)
    }

    @Test
    fun `the choices of one request are never shown for another`() = at { desk ->
        requests.take(callSam)
        settled(desk::start)
        requests.handled()
        assertEquals(emptyList(), desk.choices)
        requests.take(callAlex)
        assertEquals(emptyList(), desk.choices)
    }

    @Test
    fun `a second call while the choices are open dials nobody and looks nobody up`() = at { desk ->
        requests.take(callSam)
        settled(desk::start)
        assertTrue("Call alex" in requests.take(callAlex).orEmpty())
        assertEquals(listOf(samuel, samira), desk.choices)
        desk.choose(samuel)
        settled(desk::start)
        assertEquals(listOf(callSam to samuel.number), phone.opened)
        assertEquals(listOf("sam"), phone.lookedUp)
    }

    @Test
    fun `a request that needs a card gets it once, and is no longer asked for`() = at { desk ->
        for (action in listOf(alarm, text)) {
            requests.take(action)
            settled(desk::start)
            assertEquals(action, requests.card?.action)
            assertNull(requests.request)
            requests.card?.contact = samuel
            settled(desk::start)
            assertEquals(samuel, requests.card?.contact)
            requests.cardDone()
        }
        assertEquals(0 to 0, phone.opened.size to phone.questions)
    }

    @Test
    fun `contacts are asked for once, also when the phone is turned meanwhile`() {
        phone.isAllowed = false
        for (action in listOf(callSam, text)) {
            phone.questions = 0
            requests.take(action)
            at { desk -> settled(desk::start) }
            at { turned ->
                settled(turned::start)
                assertEquals(1, phone.questions)
                assertEquals(action, requests.request)
                settled { turned.contactsAnswered(isGranted = true) }
                turned.putAway()
                requests.cardDone()
            }
        }
        requests.take(callSam)
        at { desk -> settled(desk::start) }
        assertEquals(2, phone.questions)
    }

    @Test
    fun `a question for the contacts that was lost with its request is asked again`() {
        phone.isAllowed = false
        requests.take(callSam)
        at { desk -> settled(desk::start) }
        requests.handled()
        at { desk ->
            settled(desk::start)
            requests.take(callSam)
            settled(desk::start)
        }
        assertEquals(2, phone.questions)
    }

    @Test
    fun `after the answer a text gets its card, and a call is looked up, without access too`() = at { desk ->
        phone.isAllowed = false
        requests.take(text)
        desk.contactsAnswered(isGranted = false)
        assertEquals(text, requests.card?.action)
        assertEquals(emptyList(), phone.said)
        requests.cardDone()
        requests.take(callSam)
        phone.contacts = { emptyList() }
        settled { desk.contactsAnswered(isGranted = false) }
        assertEquals(listOf("Without contacts access I can't look up sam; pick who it's to.", "I couldn't find sam in your contacts, so pick who it's to."), phone.said)
        assertEquals(listOf(callSam to ""), phone.opened)
    }

    @Test
    fun `a granted question says nothing, and an answer without a request does nothing`() = at { desk ->
        settled { desk.contactsAnswered(isGranted = true) }
        assertEquals(0, phone.lookedUp.size)
        requests.take(callSam)
        settled { desk.contactsAnswered(isGranted = true) }
        assertEquals(emptyList(), phone.said)
        assertEquals(listOf(samuel, samira), desk.choices)
    }

    @Test
    fun `while the camera is on a text gets its card without the question for the contacts, and a call still asks`() = at { desk ->
        phone.isAllowed = false
        phone.hasCamera = true
        requests.take(text)
        settled(desk::start)
        assertEquals(text to 0, requests.card?.action to phone.questions)
        requests.cardDone()
        requests.take(callSam)
        settled(desk::start)
        assertEquals(1, phone.questions)
    }

    @Test
    fun `a number is dialled without the contacts, and a phone without a dialler says so`() = at { desk ->
        phone.isAllowed = false
        phone.hasDialler = false
        requests.take(callANumber)
        settled(desk::start)
        assertEquals(listOf(callANumber to callANumber.who), phone.opened)
        assertEquals(listOf("There's no app on this phone for calls."), phone.said)
        assertEquals(0 to 0, phone.questions to phone.lookedUp.size)
        assertNull(requests.request)
    }

    @Test
    fun `a lookup that is started again calls once`() = at { desk ->
        val begun = CountDownLatch(1)
        val answered = CountDownLatch(1)
        phone.contacts = {
            begun.countDown()
            answered.await(3, TimeUnit.SECONDS)
            listOf(samuel)
        }
        requests.take(callSam)
        desk.start()
        yield()
        assertTrue(begun.await(3, TimeUnit.SECONDS))
        desk.start()
        answered.countDown()
        settled { }
        assertEquals(listOf(callSam to samuel.number), phone.opened)
    }

    @Test
    fun `the page only draws the desk and hands it the phone`() {
        val handler = File("src/main/kotlin/app/arty/phone/PhoneActions.kt").readText().substringAfter("fun PhoneActionHandler(").substringBefore("\n}\n")
        for (wire in listOf(
            "LaunchedEffect(requests.request) { desk.start() }", "rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted -> desk.contactsAnswered(granted) }",
            "checkSelfPermission(context, Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED\n", "override fun askForContacts() = askForContacts.launch(Manifest.permission.READ_CONTACTS)\n",
            "override fun find(who: String) = findContacts(context, who)\n", "override fun open(action: PhoneAction, number: String) = open(context, action, number)\n",
            "override fun say(notice: String) = tell(notice)\n", "if (desk.choices.isNotEmpty()) {", "desk.choices.forEach { contact ->", ".clickable { desk.choose(contact) }",
            "onDismissRequest = desk::putAway", "TextButton(onClick = desk::putAway) { Text(\"Cancel\") }",
        )) assertTrue(wire in handler, wire)
        assertFalse("requests.handled()" in handler || "requests.take(" in handler)
    }

    private companion object {
        const val LONG_MS = 10_000L
    }
}
