package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

internal class FakeEar : LiveEar {
    val heard = mutableListOf<LiveEar.Listener>()
    var isOpen = false
    var isFinishing = false

    override fun open(listener: LiveEar.Listener) {
        assertFalse(isOpen, "two ears at once")
        isOpen = true
        isFinishing = false
        heard += listener
    }
    override fun finish() {
        isFinishing = true
    }
    override fun close() {
        isOpen = false
    }
}

class LiveTalkTest {
    private val ear = FakeEar()
    private val words = mutableListOf<String?>()
    private val sent = mutableListOf<String>()
    private val notices = mutableListOf<String>()
    private val talk = LiveTalk(ear, onWords = { words += it }, onSaid = { sent += it }, onNotice = { notices += it })

    @Test
    fun `while the sign is up the microphone listens inside the page, never in a window over it`() {
        assertEquals(TalkWay.InPage, LiveTalk.way(isSignUp = true, canListen = true, isMicAllowed = true))
        assertEquals(TalkWay.PhoneWindow, LiveTalk.way(isSignUp = false, canListen = true, isMicAllowed = true))
        assertEquals(TalkWay.PhoneWindow, LiveTalk.way(isSignUp = false, canListen = false, isMicAllowed = false))
    }

    @Test
    fun `without a recogniser or a yes for the microphone it waits, as Android's question would end the camera`() {
        assertEquals(TalkWay.NoRecogniser, LiveTalk.way(isSignUp = true, canListen = false, isMicAllowed = false))
        assertEquals(TalkWay.NoMicrophone, LiveTalk.way(isSignUp = true, canListen = true, isMicAllowed = false))
        assertTrue("microphone of your keyboard" in LiveTalk.NO_MICROPHONE)
    }

    @Test
    fun `what was heard shows while speaking and is sent once`() {
        talk.press()
        ear.heard.single().partly("what do")
        ear.heard.single().said(" what do I do next ")
        assertEquals(listOf("", "what do", null), words)
        assertEquals(listOf("what do I do next"), sent)
        assertFalse(ear.isOpen)
        ear.heard.single().said("again")
        ear.heard.single().partly("again")
        assertEquals(1, sent.size)
        assertNull(words.last())
    }

    @Test
    fun `a second press finishes the sentence, a third gives up`() {
        talk.press()
        talk.press()
        assertTrue(ear.isFinishing)
        assertTrue(ear.isOpen)
        talk.press()
        assertFalse(ear.isOpen)
        assertNull(words.last())
        assertTrue(sent.isEmpty())
        talk.press()
        assertEquals(2, ear.heard.size)
        assertFalse(ear.isFinishing)
    }

    @Test
    fun `leaving stops the microphone and sends nothing`() {
        talk.press()
        talk.cancel()
        assertFalse(ear.isOpen)
        ear.heard.single().said("too late")
        assertTrue(sent.isEmpty())
        assertTrue(notices.isEmpty())
        val before = words.size
        talk.cancel()
        assertEquals(before, words.size)
    }

    @Test
    fun `silence and failures say what happened, giving up says nothing`() {
        talk.press()
        ear.heard.last().said("  ")
        assertEquals(listOf(LiveTalk.problem(ArtyBoxVoice.Failure.NO_SPEECH)), notices)
        for (failure in ArtyBoxVoice.Failure.entries - ArtyBoxVoice.Failure.ABORTED) {
            notices.clear()
            talk.press()
            ear.heard.last().failed(failure)
            assertFalse(ear.isOpen)
            assertEquals(listOf(assertNotNull(LiveTalk.problem(failure))), notices)
        }
        assertNull(LiveTalk.problem(ArtyBoxVoice.Failure.ABORTED))
        assertTrue(sent.isEmpty())
    }
}
