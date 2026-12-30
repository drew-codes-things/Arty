package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class SpokenReplyWiringTest {
    private val model = File("src/main/kotlin/app/arty/ArtyViewModel.kt").readText()

    @Test
    fun `a reply that will be read aloud, in a call or outside one, is asked for as a spoken one`() {
        assertTrue(model.contains("val isSpoken = speakNextReply || inCall"))
        assertTrue(Regex("""client\.startChat\([^\n]*\n[^\n]*isSpoken\)""").containsMatchIn(model))
    }

    private fun bodyOf(function: String) = model.substringAfter("fun $function(").substringBefore("\n    }\n")

    @Test
    fun `tapping while a busy line is said silences only that line, hanging up silences everything`() {
        assertTrue(bodyOf("sayBusyLine").contains("isBusyLine = true"))
        assertTrue(bodyOf("stopSpeaking").contains("speech.stop() ?: return stopTheAnswer()"))
        assertTrue(bodyOf("stopSpeaking").contains("stillToSay.forEach"))
        assertFalse(bodyOf("stopSpeaking").contains("speakNextReply"))
        assertTrue(bodyOf("endCall").contains("stopTheAnswer()"))
        assertTrue(bodyOf("stopTheAnswer").contains("silence()"))
        listOf("speech.startOver()", "sayOnceReady = null", "tts.stop()", "speaking = false").forEach { assertTrue(bodyOf("silence").contains(it), it) }
    }
}
