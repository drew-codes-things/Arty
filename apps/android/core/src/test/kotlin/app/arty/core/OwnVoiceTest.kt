package app.arty.core

import java.io.File
import kotlin.math.abs
import kotlin.random.Random
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class OwnVoiceTest {
    private val levels = SpeakerModelCard.LEVELS
    private val folder = kotlin.io.path.createTempDirectory("voice").toFile()
    private val file = File(folder, "voice-print.json")
    private val mine = doubleArrayOf(1.0, 0.0, 0.0)
    private val other = doubleArrayOf(0.0, 1.0, 0.0)
    private var speaker = mine
    private val model = SpeakerModel { speaker.map { it.toFloat() }.toFloatArray() }
    private val sentence = MadeUp.quiet(0.6) + MadeUp.vowel(3.0) + MadeUp.quiet(0.6)

    @AfterTest
    fun clear() {
        folder.deleteRecursively()
    }

    private fun voice(open: () -> SpeakerModel? = { model }) = OwnVoice(VoiceFile(file), open)

    private fun taught() = voice().also { voice ->
        val lesson = VoiceLesson(model)
        repeat(5) { assertNull(lesson.take(sentence)) }
        assertTrue(lesson.isDone)
        assertNull(voice.learn(lesson.sentences))
    }

    @Test
    fun `it is off, and can't be switched on, until a voice was taught`() {
        val voice = voice()
        assertFalse(voice.isOn)
        assertEquals(OwnVoiceWords.NO_MODEL, voice.switch(on = true, hasModel = false))
        assertEquals(OwnVoiceWords.NOT_TAUGHT, voice.switch(on = true, hasModel = true))
        assertFalse(voice.isOn)
    }

    @Test
    fun `a taught voice is followed, another is not, and a short or unchecked one is not sure`() {
        val voice = taught()
        assertFalse(voice.isOn)
        assertNull(voice.switch(on = true, hasModel = true))
        assertTrue(voice().isOn)
        assertEquals(VoiceVerdict.Same, voice.verdict(sentence))
        assertEquals(VoiceVerdict.NotSure, voice.verdict(MadeUp.quiet(0.6) + MadeUp.vowel(0.8) + MadeUp.quiet(0.6)))
        speaker = other
        assertEquals(VoiceVerdict.Different, voice.verdict(sentence))
        assertEquals(VoiceVerdict.NotSure, voice { null }.verdict(sentence))
    }

    @Test
    fun `without a yes to the voice Arty says why it doesn't listen`() {
        assertNull(OwnVoiceWords.insteadOfListening(VoiceVerdict.Same, hasModel = true))
        assertEquals(OwnVoiceWords.SAY_IT_AGAIN, OwnVoiceWords.insteadOfListening(VoiceVerdict.NotSure, hasModel = true))
        assertEquals(OwnVoiceWords.ONLY_THE_TAUGHT_VOICE, OwnVoiceWords.insteadOfListening(VoiceVerdict.Different, hasModel = true))
        assertEquals(OwnVoiceWords.NO_MODEL, OwnVoiceWords.insteadOfListening(VoiceVerdict.NotSure, hasModel = false))
    }

    @Test
    fun `a damaged voice keeps the check on and follows nobody until it is forgotten`() {
        taught()
        file.writeText("{\"on\": false")
        val voice = voice()
        assertTrue(voice.isOn)
        assertEquals(VoiceVerdict.NotSure, voice.verdict(sentence))
        assertEquals(OwnVoiceWords.UNREADABLE, voice.switch(on = false, hasModel = true))
        voice.forget()
        assertFalse(voice.isOn)
        assertEquals(emptyList(), folder.list()!!.toList())
    }

    @Test
    fun `another voice, a short or a noisy sentence is not learned`() {
        val lesson = VoiceLesson(model)
        assertEquals(OwnVoiceWords.TOO_SHORT, lesson.take(MadeUp.quiet(1.0)))
        assertEquals(OwnVoiceWords.TOO_NOISY, lesson.take(MadeUp.vowel(4.0)))
        assertNull(lesson.take(sentence))
        speaker = other
        assertEquals(OwnVoiceWords.ANOTHER_VOICE, lesson.take(sentence))
        assertEquals(1, lesson.sentences.size)
    }

    @Test
    fun `the numbers of a voice are the ones the voice service makes`() {
        for (name in WakeSamples.names) {
            val expected = WakeSamples.facts.getJSONObject(name).getJSONArray("features")
            val found = VoiceFeatures.of(WakeSamples.clip(name)).filterIndexed { row, _ -> row % 40 == 0 }.flatMap { it.asList() }.filterIndexed { at, _ -> at % 7 == 0 }
            assertEquals(expected.length(), found.size, name)
            found.forEachIndexed { at, value -> assertTrue(abs(value - expected.getDouble(at)) < 0.001, "$name $at: $value, ${expected.getDouble(at)}") }
        }
    }

    @Test
    fun `the limits, the model and the sentences are the ones measured and used elsewhere`() {
        val script = File("../../../voice/fetch-models.sh").readText()
        assertTrue("VOICE_ID_FILE=${SpeakerModelCard.FILE}\n" in script && "VOICE_ID_SHA=${SpeakerModelCard.SHA256}\n" in script)
        assertTrue("\"same\": ${levels.same}, \"different\": ${levels.different}, \"speech_seconds\": ${levels.speechSeconds.toInt()}," in script)
        val teaching = File("../../desktop/server/process/asr_func/voice_teaching.py").readText()
        OwnVoiceWords.SENTENCES.forEach { assertTrue("\"$it\"" in teaching, it) }
    }

    @Test
    fun `a voice is decided piece by piece like in the voice service`() {
        val print = assertNotNull(SpeakerMatch.printFrom(List(5) { heard(mine) }, levels, "m"))
        assertEquals(VoiceVerdict.Same, SpeakerMatch.decide(print, heard(mine, mine), levels, "m"))
        assertEquals(VoiceVerdict.NotSure, SpeakerMatch.decide(print, heard(mine, mine, mine, other), levels, "m"))
        assertEquals(VoiceVerdict.Different, SpeakerMatch.decide(print, heard(other, other), levels, "m"))
        assertEquals(VoiceVerdict.NotSure, SpeakerMatch.decide(print, heard(mine), levels, "another"))
        assertNull(SpeakerMatch.printFrom(List(4) { heard(mine) }, levels, "m"))
        assertFalse(SpeakerMatch.sentencesAgree(List(4) { heard(mine) } + heard(other), levels))
        assertFalse(SpeakerMatch.knowsItsOwn(List(3) { heard(mine) } + List(2) { heard(other) }, levels, "m"))
    }

    private fun heard(vararg pieces: DoubleArray) = VoiceHeard(pieces.toList(), 3.0, 30.0)

    @Test
    fun `a long sentence is cut in pieces of two seconds and more`() {
        assertEquals(listOf(40_000, 40_000), SpeakerModel.piecesOf(ShortArray(80_000)).map { it.size })
        assertEquals(listOf(32_001, 32_000), SpeakerModel.piecesOf(ShortArray(64_001)).map { it.size })
        assertEquals(listOf(100), SpeakerModel.piecesOf(Random(1).nextBytes(100).map { it.toShort() }.toShortArray()).map { it.size })
    }
}
