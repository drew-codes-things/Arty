package app.arty

import app.arty.core.Spoken
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.yield
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

private const val FIRST = "The bank opens at nine."
private const val SECOND = "It closes at five."
private const val THIRD = "Bring your card."

class ServerVoiceTest {
    private val asked = mutableListOf<Pair<String, String>>()
    private val played = mutableListOf<String>()
    private val onThePhone = mutableListOf<Pair<String, String>>()
    private val finished = mutableListOf<String>()
    private var answerTo: (String) -> ByteArray? = { it.toByteArray() }
    private var isPhoneBusy = false
    private var playing: suspend () -> Boolean = { true }

    private fun withVoice(use: suspend (ServerVoice) -> Unit) = runBlocking {
        val voice = ServerVoice(
            this,
            { text, answer -> asked += text to answer; answerTo(text) },
            { wav -> played += wav.decodeToString(); playing() },
            { utterance, spoken -> onThePhone += utterance to spoken.text },
            { isPhoneBusy },
            { finished += it },
        )
        use(voice)
        repeat(50) { yield() }
        voice.stop()
    }

    private fun ServerVoice.say(utterance: String, text: String, isNew: Boolean) = say(utterance, Spoken(text), text, isNew)

    @Test
    fun `an answer is said sentence by sentence under one name`() {
        withVoice { voice ->
            voice.say("1", "$FIRST $SECOND", true)
            voice.say("2", THIRD, false)
            repeat(50) { yield() }
            voice.say("3", FIRST, true)
        }
        assertEquals(listOf(FIRST, SECOND, THIRD, FIRST), played)
        assertEquals(listOf("1", "2", "3"), finished)
        assertEquals(1, asked.take(3).map { it.second }.toSet().size)
        assertNotEquals(asked[0].second, asked[3].second)
        assertTrue(onThePhone.isEmpty())
    }

    @Test
    fun `a server that fails leaves only the rest to the phone`() {
        answerTo = { text -> if (text == THIRD) null else text.toByteArray() }
        withVoice { voice ->
            voice.say("1", FIRST, true)
            voice.say("2", "$SECOND $THIRD $FIRST", false)
            voice.say("3", SECOND, false)
            repeat(50) { yield() }
            voice.say("4", THIRD, false)
        }
        assertEquals(listOf("2" to "$THIRD $FIRST", "3" to SECOND, "4" to THIRD), onThePhone)
    }

    @Test
    fun `a sound the phone can't play leaves the whole answer to the phone too`() {
        playing = { false }
        withVoice { it.say("1", "$FIRST $SECOND", true) }
        assertEquals(listOf("1" to "$FIRST $SECOND"), onThePhone)
    }

    @Test
    fun `stop ends it at once and says nothing more`() {
        val isHeld = CompletableDeferred<Boolean>()
        playing = { isHeld.await() }
        withVoice { voice ->
            voice.say("1", "$FIRST $SECOND", true)
            repeat(50) { yield() }
            voice.stop()
        }
        assertEquals(listOf(FIRST), played)
        assertTrue(finished.isEmpty() && onThePhone.isEmpty())
    }

    @Test
    fun `an answer waits until the phone has said the one before`() {
        isPhoneBusy = true
        withVoice { voice ->
            voice.say("1", FIRST, true)
            delay(150)
            assertTrue(played.isEmpty())
            isPhoneBusy = false
            delay(150)
        }
        assertEquals(listOf(FIRST), played)
    }

    @Test
    fun `words without a letter end at once`() {
        withVoice { it.say("1", "...", true) }
        assertEquals(listOf("1"), finished)
        assertTrue(asked.isEmpty())
    }

    @Test
    fun `a stop closes the connection to the server`() = runBlocking {
        val closed = CountDownLatch(1)
        val asking = launch { untilStopped { onOpen -> onOpen(closed::countDown); closed.await(5, TimeUnit.SECONDS) } }
        delay(200)
        asking.cancel()
        withTimeout(2000) { asking.join() }
        assertEquals(0L, closed.count)
    }

    @Test
    fun `the app uses it only where the server has a choice, and silence stops it`() {
        val model = File("src/main/kotlin/app/arty/ArtyViewModel.kt").readText()
        fun bodyOf(function: String) = model.substringAfter("private fun $function").substringBefore("\n    }\n")
        assertTrue(bodyOf("say(spoken: Spoken, queueMode: Int)").contains("if (voiceChoice?.isOffered != true) return sayOnThePhone("))
        assertTrue(bodyOf("silence()").contains("serverVoice.stop()"))
        assertTrue(File("src/main/kotlin/app/arty/ui/ChatScreen.kt").readText().contains("vm.voiceChoice?.takeIf { it.isOffered }"))
    }
}
