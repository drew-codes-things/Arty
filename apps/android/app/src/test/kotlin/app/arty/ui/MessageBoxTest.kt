package app.arty.ui

import app.arty.core.ArtyException
import app.arty.core.RemoteEvent
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotSame
import kotlin.test.assertSame
import kotlin.test.assertTrue

class MessageBoxTest {
    private val box = MessageBox().also { it.edit(" run the tests ") }
    private val sent = mutableListOf<String>()
    private val refused = ArtyException(403, "Not allowed.", fromBrain = true)
    private val brokeOff = ArtyException(0, "The connection broke off.")

    private fun sending(answer: suspend () -> Unit = {}) = runBlocking { box.send { sent += it; answer() } }

    private fun arrival(text: String, type: String = "remote_message") = listOf(RemoteEvent(1, type, text))

    @Test
    fun `a message that was sent leaves the box`() {
        sending()
        assertEquals(listOf("run the tests"), sent)
        assertEquals("" to "", box.draft to box.problem)
        sending()
        assertEquals(1, sent.size)
    }

    @Test
    fun `a message that fails stays in the box as it was typed, and can be sent again`() {
        sending { throw refused }
        assertEquals(" run the tests " to "Not allowed.", box.draft to box.problem)
        assertFalse(box.isSending)
        box.seen(arrival("run the tests"))
        assertEquals(" run the tests ", box.draft)
        sending()
        assertEquals(listOf("run the tests", "run the tests"), sent)
        assertEquals("" to "", box.draft to box.problem)
    }

    @Test
    fun `while it is on its way it stays in the box, can't be changed and isn't sent twice`() = runBlocking {
        val answer = CompletableDeferred<Unit>()
        val first = launch(start = CoroutineStart.UNDISPATCHED) { box.send { sent += it; answer.await() } }
        assertTrue(box.isSending)
        box.edit("something else")
        assertEquals(" run the tests ", box.draft)
        box.send { sent += it }
        assertEquals(1, sent.size)
        answer.complete(Unit)
        first.join()
        assertEquals("" to false, box.draft to box.isSending)
    }

    @Test
    fun `a message that may have arrived says so, and leaves the box once the computer shows it`() {
        sending { throw brokeOff }
        assertEquals("The connection broke off. ${MessageBox.MAY_HAVE_ARRIVED}", box.problem)
        box.seen(arrival("another message") + arrival("run the tests", type = "user"))
        assertEquals(" run the tests ", box.draft)
        box.seen(arrival("run the tests"))
        assertEquals("" to "", box.draft to box.problem)
    }

    @Test
    fun `a message the computer shows before the sending breaks off leaves the box`() {
        sending {
            box.seen(arrival("run the tests"))
            assertEquals(" run the tests ", box.draft)
            throw brokeOff
        }
        assertEquals("" to "", box.draft to box.problem)
    }

    @Test
    fun `what was typed after a failure is not taken away by the message before it`() {
        sending { throw brokeOff }
        box.edit("run the tests and the linter")
        box.seen(arrival("run the tests"))
        assertEquals("run the tests and the linter", box.draft)
    }

    @Test
    fun `the same words of someone else don't empty a box that sent nothing`() {
        box.seen(arrival("run the tests"))
        assertEquals(" run the tests ", box.draft)
    }

    private val busy = ArtyException(429, "Try again in a moment.", fromBrain = true)

    private fun sendingAgain(answer: suspend () -> Unit = {}) {
        box.edit("run the tests")
        sending(answer)
    }

    @Test
    fun `a refused message stays when the same words sent before it show up meanwhile`() {
        sending()
        sendingAgain {
            box.seen(arrival("run the tests"))
            throw busy
        }
        assertEquals("run the tests" to "Try again in a moment.", box.draft to box.problem)
        box.seen(arrival("run the tests"))
        assertEquals("run the tests" to "Try again in a moment.", box.draft to box.problem)
    }

    @Test
    fun `a message that broke off leaves the box only for its own arrival, not for the same words sent before it`() {
        for (isSeenMeanwhile in listOf(true, false)) {
            sendingAgain()
            sendingAgain {
                if (isSeenMeanwhile) box.seen(arrival("run the tests"))
                throw brokeOff
            }
            if (!isSeenMeanwhile) box.seen(arrival("run the tests"))
            assertEquals("run the tests" to "The connection broke off. ${MessageBox.MAY_HAVE_ARRIVED}", box.draft to box.problem)
            box.seen(arrival("run the tests"))
            assertEquals("" to "", box.draft to box.problem)
        }
    }

    @Test
    fun `both arrivals in one reading empty the box`() {
        sending()
        sendingAgain { throw brokeOff }
        box.seen(arrival("run the tests") + arrival("run the tests"))
        assertEquals("" to "", box.draft to box.problem)
    }

    @Test
    fun `a refused message leaves no arrival to wait for`() {
        sending { throw busy }
        sendingAgain { throw brokeOff }
        box.seen(arrival("run the tests"))
        assertEquals("" to "", box.draft to box.problem)
    }

    @Test
    fun `the arrival of a message that was sent doesn't take the same words typed after it`() {
        sending()
        box.edit("run the tests")
        box.seen(arrival("run the tests"))
        assertEquals("run the tests", box.draft)
    }

    @Test
    fun `a message that arrived doesn't count for the next one that fails`() {
        sending { box.seen(arrival("run the tests")) }
        sendingAgain { throw brokeOff }
        assertEquals("run the tests", box.draft)
        assertTrue(MessageBox.MAY_HAVE_ARRIVED in box.problem)
    }

    @Test
    fun `a message is sent away from the thread of the page`() = runBlocking {
        val page = Thread.currentThread()
        var sender: Thread? = null
        box.sendInBackground { sender = Thread.currentThread() }
        assertNotSame(page, checkNotNull(sender))
        assertEquals("", box.draft)
        assertTrue("viewModelScope.launch { box.sendInBackground(deliver) }" in File("src/main/kotlin/app/arty/ui/MessageBox.kt").readText())
    }

    @Test
    fun `a sending that is cut short keeps the message and frees the box`() = runBlocking {
        val cut = launch(start = CoroutineStart.UNDISPATCHED) { box.send { CompletableDeferred<Unit>().await() } }
        cut.cancelAndJoin()
        assertEquals(" run the tests " to false, box.draft to box.isSending)
    }

    @Test
    fun `each session keeps a box of its own`() {
        val boxes = MessageBoxes()
        assertSame(boxes.of("a"), boxes.of("a"))
        assertNotSame(boxes.of("a"), boxes.of("b"))
    }

    @Test
    fun `the page writes, sends and shows through the box, and passes on only news`() {
        val page = File("src/main/kotlin/app/arty/ui/ComputersScreen.kt").readText()
        val session = page.substringAfter("fun SessionView(").substringBefore("\n}\n")
        for (wire in listOf(
            "val box = boxes.of(session.id)\n", "val draft = box.draft\n", "boxes.send(box) { client.remoteMessage(session.id, it) }", "if (seenAt != null) box.seen(read.events)\n",
            "value = draft, onValueChange = box::edit, enabled = !ended, readOnly = box.isSending,", "if (box.problem.isNotBlank()) Text(box.problem,",
        )) assertTrue(wire in session, wire)
        assertEquals(1, Regex("""remoteMessage\(""").findAll(page).count())
        assertTrue("val boxes: MessageBoxes = viewModel()" in page)
    }
}
