package app.arty.core

import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class OwnPcTest {
    private val free = OwnPcView(isEnabled = true, state = "free", holder = "", isHere = false)

    private class FakePc : PcCalls {
        val asked = mutableListOf<String>()
        val batches = mutableListOf<Pair<Int, List<PcEvent>>>()
        var pictures = ArrayDeque<() -> PcPicture?>()
        var views = ArrayDeque<OwnPcView>()
        var inputFailures = ArrayDeque<ArtyException>()
        var whenSending: () -> Unit = {}
        val names = ArrayDeque<String>()
        val sentIn = mutableListOf<String>()

        override fun openPcSession() = (names.removeFirstOrNull() ?: "s1").also { asked += "open" }

        override fun pcPicture(session: String, after: String): PcPicture? {
            asked += "frame after $after"
            return pictures.removeFirst()()
        }

        override fun sendPcInput(session: String, number: Int, events: List<PcEvent>) {
            batches += number to events
            sentIn += session
            whenSending()
            inputFailures.removeFirstOrNull()?.let { throw it }
        }

        override fun stepPc(session: String, step: String): OwnPcView {
            asked += step
            return views.removeFirstOrNull() ?: OwnPcView(true, "free", "", false)
        }
    }

    @Test
    fun `the page says who has the PC in the iPhone's words`() {
        assertEquals("You have Arty's PC. Arty does nothing there until you hand it back.", OwnPc.statusLine(free.copy(state = "held", isHere = true)))
        assertEquals("Sam's phone has Arty's PC. Arty does nothing there until it is handed back.", OwnPc.statusLine(free.copy(state = "held", holder = "Sam's phone")))
        assertEquals("One of your devices is taking over Arty's PC. Arty is finishing one step first.", OwnPc.statusLine(free.copy(state = "taking")))
        assertEquals("Arty's PC is paused after a takeover. Arty waits until you hand it back.", OwnPc.statusLine(free.copy(state = "paused")))
        assertEquals("", OwnPc.statusLine(free))
        assertEquals("This is switched off in Arty's settings (pc_takeover).", OwnPc.statusLine(free.copy(isEnabled = false)))
    }

    @Test
    fun `each button is there only when it can do something`() {
        fun shown(view: OwnPcView, isWatching: Boolean) = OwnPc.buttons(view, isWatching)
        assertEquals(setOf(PcButton.Watch), shown(free, false))
        assertEquals(setOf(PcButton.TakeOver), shown(free, true))
        assertEquals(setOf(PcButton.HandBack), shown(free.copy(state = "held", isHere = true), true))
        assertEquals(emptySet(), shown(free.copy(state = "held", holder = "Sam's phone"), true))
        assertEquals(setOf(PcButton.Watch, PcButton.HandBack), shown(free.copy(state = "paused"), false))
        assertEquals(emptySet(), shown(free.copy(isEnabled = false), false))
    }

    @Test
    fun `watching asks for what changed since the last picture and stops when it is left`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.pictures += { PcPicture(byteArrayOf(1), "m1") }
        pc.pictures += { null }
        pc.pictures += { session.leave(); PcPicture(byteArrayOf(2), "m2") }
        val shown = mutableListOf<Byte>()
        session.open()
        session.watch { shown += it.first() }
        assertContentEquals(listOf<Byte>(1), shown)
        assertEquals(listOf("open", "frame after ", "frame after m1", "frame after m1", "leave"), pc.asked)
        assertFalse(session.isOpen)
    }

    @Test
    fun `a view that opens after the page was left is given up at once`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.isWanted = false
        session.open()
        assertFalse(session.isOpen)
        assertEquals(listOf("open", "leave"), pc.asked)
    }

    @Test
    fun `an ended view stops at once and a dropped line only after five tries`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.pictures += { throw ArtyException(410, "this view has ended") }
        session.open()
        assertEquals(410, assertFailsWith<ArtyException> { session.watch { } }.status)
        assertFalse(session.isOpen)
        repeat(5) { pc.pictures += { throw ArtyException(0, "no connection") } }
        session.open()
        assertFailsWith<ArtyException> { session.watch { } }
        assertTrue(pc.pictures.isEmpty())
    }

    @Test
    fun `taking over asks again until Arty finished its step`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.views += free.copy(state = "taking")
        pc.views += free.copy(state = "held", isHere = true)
        val told = mutableListOf<String>()
        session.open()
        session.take { told += it.state }
        assertEquals(listOf("taking", "held"), told)
    }

    @Test
    fun `steps go in order, with only the newest of several moves`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        listOf(PcEvent.move(0.1, 0.1), PcEvent.move(0.2, 0.2), PcEvent.press("down", "left", 0.2, 0.2), PcEvent.press("up", "left", 0.2, 0.2)).forEach(session::add)
        session.sendWaiting()
        session.add(PcEvent.keys("enter"))
        session.sendWaiting()
        assertEquals(listOf(1, 2), pc.batches.map { it.first })
        assertEquals(listOf("move", "down", "up"), pc.batches[0].second.map { it.type })
        assertEquals(0.2, pc.batches[0].second[0].fields["x"])
    }

    @Test
    fun `a step added while others are sent is not left behind`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        session.add(PcEvent.text("a"))
        pc.whenSending = { if (pc.batches.size == 1) { session.add(PcEvent.text("b")); session.sendWaiting() } }
        session.sendWaiting()
        assertEquals(listOf("a", "b"), pc.batches.map { it.second.single().fields["text"] })
    }

    @Test
    fun `a batch that lost its line is sent once more with the same number, a refused one is not`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        pc.inputFailures += ArtyException(0, "no connection")
        session.add(PcEvent.text("a"))
        session.sendWaiting()
        assertEquals(listOf(1, 1), pc.batches.map { it.first })
        pc.inputFailures += ArtyException(409, "you don't have the mouse")
        session.add(PcEvent.text("b"))
        assertFailsWith<ArtyException> { session.sendWaiting() }
        session.add(PcEvent.text("c"))
        session.sendWaiting()
        assertEquals(listOf("a", "a", "b", "c"), pc.batches.map { it.second.single().fields["text"] })
    }

    private val offline get() = ArtyException(0, "no connection")
    private val letGoOfLeft = PcEvent.press("up", "left", 0.4, 0.4)

    private fun typesSent(pc: FakePc) = pc.batches.map { batch -> batch.second.map { it.type } }

    @Test
    fun `a button let go while a drag fails is let go as soon as the line is back`() {
        val pc = FakePc()
        val waits = mutableListOf<Long>()
        val session = PcSession(pc) { waits += it }
        session.open()
        session.add(PcEvent.move(0.3, 0.3))
        repeat(4) { pc.inputFailures += offline }
        pc.whenSending = { if (pc.batches.size == 2) listOf(PcEvent.move(0.4, 0.4), letGoOfLeft, PcEvent.text("late")).forEach(session::add) }
        assertEquals(0, assertFailsWith<ArtyException> { session.sendWaiting() }.status)
        assertEquals(listOf(listOf("move"), listOf("move"), listOf("up"), listOf("up"), listOf("up")), typesSent(pc))
        assertEquals(listOf(1, 1, 2, 3, 4), pc.batches.map { it.first })
        assertEquals(2, waits.size)
        assertTrue(session.isOpen)
        session.add(PcEvent.text("next"))
        session.sendWaiting()
        assertEquals("next", pc.batches.last().second.single().fields["text"])
    }

    @Test
    fun `a button let go in the very batch that fails is still let go, also when the PC itself did not answer`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        listOf(PcEvent.press("down", "left", 0.2, 0.2), PcEvent.move(0.4, 0.4), letGoOfLeft).forEach(session::add)
        repeat(2) { pc.inputFailures += ArtyException(502, "Arty's PC didn't answer") }
        assertEquals(502, assertFailsWith<ArtyException> { session.sendWaiting() }.status)
        assertEquals(listOf(listOf("down", "move", "up"), listOf("up"), listOf("up")), typesSent(pc))
    }

    @Test
    fun `a button let go while it is being let go again is not left behind`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        session.add(letGoOfLeft)
        repeat(2) { pc.inputFailures += offline }
        pc.whenSending = { if (pc.batches.size == 3) session.add(PcEvent.press("up", "right", 0.5, 0.5)) }
        assertFailsWith<ArtyException> { session.sendWaiting() }
        assertEquals(listOf("left", "left", "left", "right"), pc.batches.map { it.second.single().fields["button"] })
    }

    @Test
    fun `taking over ends when a button can't be let go five times or the view has ended`() {
        fun tries(vararg failures: ArtyException): Pair<Int, Boolean> {
            val pc = FakePc()
            val session = PcSession(pc) {}
            session.open()
            session.add(letGoOfLeft)
            pc.inputFailures += failures
            assertFailsWith<ArtyException> { session.sendWaiting() }
            return pc.batches.size to session.isOpen
        }
        assertEquals(7 to false, tries(*Array(9) { offline }))
        assertEquals(3 to false, tries(offline, offline, ArtyException(410, "this view has ended")))
        assertEquals(3 to true, tries(offline, offline, ArtyException(409, "you don't have the mouse")))
    }

    private fun FakePc.openedAnewAfter(batch: Int, session: PcSession, vararg typed: PcEvent) {
        names += listOf("s1", "s2")
        session.open()
        whenSending = {
            if (batches.size == batch) {
                session.leave()
                session.open()
                typed.forEach(session::add)
            }
        }
    }

    @Test
    fun `a view opened anew while the old one fails gets only its own steps, in its own name`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.openedAnewAfter(1, session, PcEvent.text("new"))
        session.add(letGoOfLeft)
        pc.inputFailures += ArtyException(502, "Arty's PC didn't answer")
        session.sendWaiting()
        assertEquals(listOf("s1", "s2"), pc.sentIn)
        assertEquals(listOf(listOf("up"), listOf("text")), typesSent(pc))
        assertTrue(session.isOpen)
    }

    @Test
    fun `a batch sent once more keeps the name of the view it was made for`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.openedAnewAfter(1, session)
        session.add(PcEvent.text("old"))
        pc.inputFailures += offline
        session.sendWaiting()
        assertEquals(listOf("s1", "s1"), pc.sentIn)
    }

    @Test
    fun `the end of an old view does not end the one opened since`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.openedAnewAfter(2, session, PcEvent.text("new"))
        session.add(letGoOfLeft)
        pc.inputFailures += listOf(ArtyException(502, "Arty's PC didn't answer"), ArtyException(410, "this view has ended"))
        session.sendWaiting()
        assertTrue(session.isOpen)
        assertEquals(listOf("s1", "s1", "s2"), pc.sentIn)
        assertEquals("new", pc.batches.last().second.single().fields["text"])
    }

    @Test
    fun `a view that ended with nothing opened since drops what waits and says why`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        session.add(letGoOfLeft)
        pc.whenSending = { if (pc.batches.size == 2) session.add(PcEvent.text("late")) }
        pc.inputFailures += List(2) { ArtyException(410, "this view has ended") }
        assertEquals(410, assertFailsWith<ArtyException> { session.sendWaiting() }.status)
        session.open()
        session.sendWaiting()
        assertEquals(2, pc.batches.size)
        session.add(PcEvent.text("next"))
        session.sendWaiting()
        assertEquals(3, pc.batches.size)
    }

    @Test
    fun `letting go releases every key and button and drops what waits`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        session.open()
        session.add(PcEvent.text("a"))
        session.letGo()
        session.sendWaiting()
        assertEquals(listOf("open", "release"), pc.asked)
        assertTrue(pc.batches.isEmpty())
        assertTrue(session.isOpen)
    }

    @Test
    fun `leaving gives up the mouse and keyboard and nothing that waits is sent any more`() {
        val pc = FakePc()
        val session = PcSession(pc) {}
        pc.views += free.copy(state = "held", isHere = true)
        session.open()
        session.take { }
        session.add(PcEvent.text("a"))
        session.leave()
        session.sendWaiting()
        assertEquals(listOf("open", "take", "leave"), pc.asked)
        assertTrue(pc.batches.isEmpty())
        assertFalse(session.isOpen)
    }

    @Test
    fun `a keyboard's keys become named keys, shortcuts or text`() {
        assertEquals(PcEvent.keys("enter"), PcKeys.event("enter", null, isCtrl = false, isAlt = false, isShift = false))
        assertEquals(PcEvent.keys("shift", "tab"), PcKeys.event("tab", null, isCtrl = false, isAlt = false, isShift = true))
        assertEquals(PcEvent.keys("ctrl", "shift", "c"), PcKeys.event(null, 'C', isCtrl = true, isAlt = false, isShift = true))
        assertEquals(PcEvent.text("ä"), PcKeys.event(null, 'ä', isCtrl = false, isAlt = false, isShift = false))
        assertNull(PcKeys.event(null, 'ä', isCtrl = true, isAlt = false, isShift = false))
        assertNull(PcKeys.event(null, null, isCtrl = false, isAlt = false, isShift = false))
    }

    @Test
    fun `a place on the picture is a share of it and never outside`() {
        assertEquals(0.5, PcEvent.share(50f, 100))
        assertEquals(0.0, PcEvent.share(-3f, 100))
        assertEquals(1.0, PcEvent.share(130f, 100))
        assertEquals(0.0, PcEvent.share(1f, 0))
    }
}
