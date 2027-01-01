package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class SpeakingVoiceTest {
    private val both = VoiceChoice("british", listOf("british", "american"))

    @Test
    fun `the choice is offered only where the server has more than one voice`() {
        assertEquals(both, VoiceChoice.fromJson(JSONObject("""{"voice": "british", "default": "british", "choices": ["british", "american"]}""")))
        assertTrue(both.isOffered)
        assertFalse(VoiceChoice.fromJson(JSONObject("""{"voice": "british", "default": "british", "choices": []}""")).isOffered)
        assertFalse(VoiceChoice.fromJson(JSONObject("{}")).isOffered)
    }

    @Test
    fun `the menu names the voice and a tap takes the other one`() {
        assertEquals("Voice: British", both.label)
        assertEquals("american", both.other)
        assertEquals("british", both.copy(voice = "american").other)
        assertEquals("british", both.copy(voice = "odd").other)
    }

    @Test
    fun `an answer is cut into sentences and a long first one at a comma`() {
        assertEquals(listOf("It is nine.", "You're late!", "Run."), SpeechPieces.of("It is nine. You're late!\nRun.", true))
        val long = "After the rain has gone in the afternoon, you can hang the washing outside, because it stays dry until about 7,500 people leave."
        assertEquals(listOf("After the rain has gone in the afternoon,", "you can hang the washing outside,", long.drop(76)), SpeechPieces.of(long, true))
        assertEquals(long, SpeechPieces.of(long, false).joinToString(" "))
    }

    @Test
    fun `no piece is too long and none is empty`() {
        val words = "word ".repeat(300).trim()
        val pieces = SpeechPieces.of(words, true)
        assertTrue(pieces.all { it.length <= 80 } && pieces.first().length <= 60)
        assertEquals(words, pieces.joinToString(" "))
        assertEquals(1000, SpeechPieces.of("a".repeat(1000), true).sumOf { it.length })
        assertEquals(emptyList(), SpeechPieces.of("... !", true))
    }
}
