package app.arty.phone

import app.arty.core.AppFacts
import app.arty.core.PhoneAction
import app.arty.core.ScreenField
import app.arty.core.ScreenPlan
import app.arty.core.ScreenReading
import app.arty.core.ScreenReadings
import app.arty.core.ScreenSeen
import app.arty.core.ScreenStep
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ScreenCardTest {
    private val notes = InstalledApp("Notes", "org.example.notes")
    private val otherNotes = InstalledApp("Notes Pro", "org.example.pro")
    private val tap = ScreenStep(ScreenStep.Kind.TAP, "Search")
    private val neverAnswers = CountDownLatch(1)

    @AfterTest
    fun letGo() = neverAnswers.countDown()

    private class Phone(val installed: () -> List<InstalledApp>, val whyNot: (InstalledApp?) -> String?) : CardQuestions {
        val asked = mutableListOf<InstalledApp?>()
        override fun installed() = installed.invoke()
        override fun whyNot(app: InstalledApp?): String? = whyNot.invoke(app).also { asked += app }
    }

    private fun waitsForever() {
        neverAnswers.await(3, TimeUnit.SECONDS)
    }

    private fun reading(of: InstalledApp = notes, title: String = "Shopping") =
        ScreenReading(1, "chat", AppFacts(of.packageName, of.label), ScreenSeen(setOf(of.packageName), listOf(ScreenField(ScreenField.Role.BUTTON, "Search")), title = title), 0)

    private fun card(phone: Phone, reading: ScreenReading? = reading(), vararg steps: ScreenStep = arrayOf(tap)) =
        ScreenCard(PhoneAction(PhoneAction.SCREEN, screen = ScreenPlan("Notes", steps.toList(), 1)), reading, phone, SHORT_MS)

    private fun checked(card: ScreenCard) = card.also { runBlocking { it.findApps(); it.check() } }

    @Test
    fun `a card can be allowed once the answer is there, and not before`() {
        val card = card(Phone({ listOf(notes) }, { null }))
        runBlocking { card.findApps() }
        assertEquals(notes, card.app)
        assertFalse(card.mayBeAllowed)
        assertEquals(ScreenCard.LOOKING, card.note)
        runBlocking { card.check() }
        assertTrue(card.mayBeAllowed)
        assertNull(card.note)
    }

    @Test
    fun `an app that is refused can't be allowed`() {
        val card = checked(card(Phone({ listOf(notes) }, { "Never." })))
        assertEquals("Never.", card.note)
        card.allow()
        assertNull(card.starting)
    }

    @Test
    fun `of several apps none is chosen, and each one chosen is asked about anew`() {
        val phone = Phone({ listOf(notes, otherNotes) }, { if (it == otherNotes) "Never." else null })
        val card = checked(card(phone, reading = null, steps = emptyArray()))
        assertEquals(listOf(notes, otherNotes), card.apps)
        assertNull(card.app)
        assertFalse(card.mayBeAllowed)
        card.choose(notes)
        assertFalse(card.mayBeAllowed)
        runBlocking { card.check() }
        assertTrue(card.mayBeAllowed)
        card.choose(otherNotes)
        assertFalse(card.mayBeAllowed)
        assertEquals(ScreenCard.LOOKING, card.whyNot)
        runBlocking { card.check() }
        assertEquals("Never.", card.whyNot)
        assertEquals(listOf(null, notes, otherNotes), phone.asked)
    }

    @Test
    fun `an answer about the app chosen before is not taken for the one chosen now`() = runBlocking {
        val answered = CountDownLatch(1)
        val card = card(Phone({ listOf(notes, otherNotes) }, { answered.await(3, TimeUnit.SECONDS); null }), reading = null, steps = emptyArray())
        card.findApps()
        card.choose(notes)
        val check = launch(start = CoroutineStart.UNDISPATCHED) { card.check() }
        card.choose(otherNotes)
        answered.countDown()
        check.join()
        assertEquals(ScreenCard.LOOKING, card.whyNot)
        assertFalse(card.mayBeAllowed)
    }

    @Test
    fun `steps without a reading are out of date, a screen without a name is refused for a tap and not for a scroll`() {
        val phone = Phone({ listOf(notes) }, { null })
        assertEquals(ScreenReadings.OUT_OF_DATE, checked(card(phone, reading = null)).whyNot)
        assertEquals(ScreenReadings.NAMELESS, checked(card(phone, reading(title = ""))).whyNot)
        assertNull(checked(card(phone, reading(title = ""), ScreenStep(ScreenStep.Kind.SCROLL_DOWN))).whyNot)
    }

    @Test
    fun `only the app of the reading can be worked`() {
        val card = checked(card(Phone({ listOf(notes, otherNotes) }, { null }), reading(otherNotes)))
        assertEquals(listOf(otherNotes), card.apps)
        assertEquals(otherNotes, card.app)
    }

    @Test
    fun `a lookup that throws or takes too long ends in no`() {
        for (trouble in listOf<() -> Unit>({ error("The phone's list is gone") }, ::waitsForever)) {
            val refused = checked(card(Phone({ listOf(notes) }, { trouble(); null })))
            assertEquals(ScreenCard.NOT_CHECKED, refused.whyNot)
            assertFalse(refused.mayBeAllowed)
            val unlisted = checked(card(Phone({ trouble(); listOf(notes) }, { null })))
            assertFalse(unlisted.mayBeAllowed)
            assertNull(unlisted.apps)
            assertEquals(ScreenCard.NOT_CHECKED, unlisted.note)
        }
    }

    @Test
    fun `after Allow the card says that it checks once more, and nothing else can be chosen or allowed`() {
        val card = checked(card(Phone({ listOf(notes, otherNotes) }, { null }), reading()))
        card.allow()
        assertEquals(notes, card.starting)
        assertEquals("Checking Notes once more before it opens...", card.note)
        assertFalse(card.mayBeAllowed)
        card.choose(otherNotes)
        assertEquals(notes, card.app)
    }

    @Test
    fun `an app found after the first answer waits for an answer of its own`() {
        val card = card(Phone({ listOf(notes) }, { app -> "Never.".takeIf { app != null } }))
        runBlocking { card.check() }
        runBlocking { card.findApps() }
        assertEquals(notes, card.app)
        assertFalse(card.mayBeAllowed)
        assertEquals(ScreenCard.LOOKING, card.note)
        runBlocking { card.check() }
        assertEquals("Never.", card.note)
    }

    @Test
    fun `a card that comes back after a turn has the app chosen before, checks it anew and has allowed nothing`() {
        val phone = Phone({ listOf(notes, otherNotes) }, { null })
        val before = checked(card(phone, reading = null, steps = emptyArray()).also { it.choose(otherNotes) })
        before.allow()
        before.close()
        val back = ScreenCard(PhoneAction(PhoneAction.SCREEN, screen = ScreenPlan("Notes", emptyList(), 1)), null, phone, SHORT_MS, chosenBefore = otherNotes)
        runBlocking { back.findApps() }
        assertEquals(otherNotes to ScreenCard.LOOKING, back.app to back.whyNot)
        assertNull(back.starting)
        assertFalse(back.mayBeAllowed)
        runBlocking { back.check() }
        assertTrue(back.mayBeAllowed)
        assertNull(back.starting)
    }

    @Test
    fun `an app chosen before that is not among those found now is not chosen`() {
        val back = ScreenCard(PhoneAction(PhoneAction.APP, app = "Notes"), null, Phone({ listOf(notes, otherNotes) }, { null }), SHORT_MS, chosenBefore = InstalledApp("Notes", "org.example.gone"))
        runBlocking { back.findApps() }
        assertNull(back.app)
    }

    @Test
    fun `the same app chosen again keeps its answer`() {
        val card = checked(card(Phone({ listOf(notes) }, { null })))
        card.choose(notes)
        assertNull(card.whyNot)
        assertTrue(card.mayBeAllowed)
    }

    @Test
    fun `a card that only opens an app asks nothing about its kind`() {
        val phone = Phone({ listOf(notes, otherNotes) }, { "Never." })
        val card = ScreenCard(PhoneAction(PhoneAction.APP, app = "Notes"), null, phone, SHORT_MS)
        assertNull(card.whyNot)
        runBlocking { card.findApps() }
        card.choose(otherNotes)
        assertNull(card.whyNot)
        runBlocking { card.check() }
        assertNull(card.whyNot)
        assertEquals(emptyList(), phone.asked)
    }

    @Test
    fun `a question to Android leaves the thread that asks`() {
        val asking = Thread.currentThread()
        assertNotEquals(asking, runBlocking { inTime(asking) { Thread.currentThread() } })
    }

    @Test
    fun `more questions than processors can hang at once without keeping another one waiting`() = runBlocking {
        val begun = CountDownLatch(Runtime.getRuntime().availableProcessors() + 1)
        val asked = List(begun.count.toInt()) { launch(start = CoroutineStart.UNDISPATCHED) { inTime(Unit, LONG_MS) { begun.countDown(); waitsForever() } } }
        assertTrue(begun.await(2, TimeUnit.SECONDS))
        neverAnswers.countDown()
        asked.forEach { it.join() }
    }

    @Test
    fun `a question that breaks badly doesn't end the ones after it`() {
        assertFailsWith<LinkageError> { runBlocking { inTime("instead") { throw LinkageError("a part of Android is missing") } } }
        assertEquals("answered", runBlocking { inTime("instead") { "answered" } })
    }

    @Test
    fun `contacts are waited for for five seconds`() = assertEquals(5_000L, CONTACTS_LIMIT_MS)

    private val sam = Contact("Sam", "01000 1")
    private val samuel = Contact("Samuel", "01000 2")
    private val samira = Contact("Samira", "01000 3")

    private class Calls(private val limitMs: Long) {
        val made = mutableListOf<Pair<Contact?, String>>()
        val offered = mutableListOf<List<Contact>>()
        suspend fun lookUp(find: () -> List<Contact>) = lookUpCall("sam", limitMs, offered::add, { contact, why -> made += contact to why }, find)
    }

    private fun calls(limitMs: Long = LONG_MS, find: () -> List<Contact>) = Calls(limitMs).also { runBlocking { it.lookUp(find) } }

    @Test
    fun `one match or the whole name is called, several are offered, and nobody is said in words`() {
        assertEquals(listOf<Pair<Contact?, String>>(samuel to ""), calls { listOf(samuel) }.made)
        assertEquals(listOf<Pair<Contact?, String>>(sam to ""), calls { listOf(sam, samuel) }.made)
        val several = calls { listOf(samuel, samira) }
        assertEquals(listOf(listOf(samuel, samira)) to 0, several.offered to several.made.size)
        assertEquals(listOf<Pair<Contact?, String>>(null to "I couldn't find sam in your contacts"), calls { emptyList() }.made)
        assertEquals(listOf<Pair<Contact?, String>>(null to "I couldn't look up sam in time"), calls(SHORT_MS) { waitsForever(); listOf(sam) }.made)
    }

    @Test
    fun `a lookup that is broken off calls nobody, and the one after it calls once`() = runBlocking {
        val calls = Calls(LONG_MS)
        val answered = CountDownLatch(1)
        val begun = CountDownLatch(1)
        val brokenOff = launch(start = CoroutineStart.UNDISPATCHED) { calls.lookUp { begun.countDown(); answered.await(3, TimeUnit.SECONDS); listOf(sam) } }
        assertTrue(begun.await(3, TimeUnit.SECONDS))
        answered.countDown()
        brokenOff.cancelAndJoin()
        assertEquals(0, calls.made.size)
        calls.lookUp { listOf(sam) }
        assertEquals(1, calls.made.size)
    }

    private val facts = AppFacts("org.example.notes", "Notes", offersAVpn = true)

    private fun started(isStillOpen: () -> Boolean = { true }, lookUp: () -> AppFacts): Pair<String?, List<AppFacts>> {
        val begun = mutableListOf<AppFacts>()
        return runBlocking { startWork(lookUp, isStillOpen, SHORT_MS) { begun += it; "Refused." } } to begun
    }

    @Test
    fun `the start passes on every fact and what was said to it`() {
        assertEquals("Refused." to listOf(facts), started { facts })
    }

    @Test
    fun `an answer after the card was closed opens nothing and says nothing`() {
        val card = card(Phone({ emptyList() }, { null }))
        assertEquals<Pair<String?, List<AppFacts>>>(null to emptyList(), started(card::isOpen) { card.close(); facts })
    }

    @Test
    fun `an answer that is late or fails opens nothing and says so`() {
        for (lookUp in listOf<() -> AppFacts>({ waitsForever(); facts }, { throw SecurityException("no") })) {
            val (said, begun) = started(lookUp = lookUp)
            assertEquals(ScreenCard.NOT_CHECKED, assertNotNull(said))
            assertEquals(emptyList(), begun)
        }
        assertEquals(10_000L, LOOKUP_LIMIT_MS)
    }

    private companion object {
        const val SHORT_MS = 400L
        const val LONG_MS = 10_000L
    }
}
