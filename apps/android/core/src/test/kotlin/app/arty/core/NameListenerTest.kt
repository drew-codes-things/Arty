package app.arty.core

import kotlin.math.PI
import kotlin.math.sin
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class CountingEmbedding(private val marks: (Int) -> Boolean = { false }) : WakeEmbedding {
    var asked = 0
    private var frames = 0

    override fun framesOf(samples: FloatArray): Array<FloatArray> {
        asked++
        return Array((samples.size - WakeSpotter.FIRST_FRAME_SAMPLES) / WakeSpotter.FRAME_HOP_SAMPLES + 1) { FloatArray(WakeSpotter.EMBEDDING_SIZE) { if (marks(frames)) 1f else 0f }.also { frames++ } }
    }
}

object MadeUp {
    private const val VOICE_HZ = 140
    private const val WHOLE_TURN = 2 * PI

    fun vowel(seconds: Double, loudness: Int = 6000) = ShortArray((seconds * WakeSpotter.SAMPLE_RATE).toInt()) {
        (loudness * (1..4).sumOf { part -> sin(WHOLE_TURN * VOICE_HZ * part * it / WakeSpotter.SAMPLE_RATE) / part } / 2).toInt().toShort()
    }

    fun hiss(seconds: Double, loudness: Int) = Random(7).let { random -> ShortArray((seconds * WakeSpotter.SAMPLE_RATE).toInt()) { random.nextInt(-loudness, loudness + 1).toShort() } }

    fun quiet(seconds: Double) = hiss(seconds, 12)

    val lastFrameDecides = WakeClassifier(
        mapOf(
            "mean" to filled(WakeSpotter.WINDOW_FRAMES * WakeSpotter.EMBEDDING_SIZE, 0f), "scale" to filled(WakeSpotter.WINDOW_FRAMES * WakeSpotter.EMBEDDING_SIZE, 1f),
            "hidden_weights" to NumpyArray(emptyList(), FloatArray(WakeSpotter.WINDOW_FRAMES * WakeSpotter.EMBEDDING_SIZE) { if (it == (WakeSpotter.WINDOW_FRAMES - 1) * WakeSpotter.EMBEDDING_SIZE) 1f else 0f }),
            "hidden_bias" to filled(1, 0f), "output_weights" to filled(1, 20f), "output_bias" to filled(1, -10f),
        ),
    )

    private fun filled(size: Int, value: Float) = NumpyArray(listOf(size), FloatArray(size) { value })
}

class NameListenerTest {
    private fun listener(embedding: WakeEmbedding, keepsTheVoice: Boolean = false) = NameListener(WakeSpotter(embedding, MadeUp.lastFrameDecides)) { keepsTheVoice }

    @Test
    fun `quiet, hiss, clicks and a steady fan never wake the model`() {
        val clicks = ShortArray(5 * WakeSpotter.SAMPLE_RATE) { if (it % 8000 < 20) 20_000 else 0 }
        for (sound in listOf(ShortArray(80_000), MadeUp.quiet(5.0), MadeUp.hiss(5.0, 3000), clicks)) {
            val embedding = CountingEmbedding()
            assertNull(listener(embedding).hear(sound))
            assertEquals(0, embedding.asked)
        }
    }

    @Test
    fun `the model runs while somebody speaks and stops soon after`() {
        val embedding = CountingEmbedding()
        val listener = listener(embedding)
        listener.hear(MadeUp.quiet(1.0) + MadeUp.vowel(1.0))
        val whileSpeaking = embedding.asked
        assertTrue(whileSpeaking > 0)
        listener.hear(MadeUp.quiet(1.5))
        val soonAfter = embedding.asked
        listener.hear(MadeUp.quiet(20.0))
        assertEquals(soonAfter, embedding.asked)
    }

    @Test
    fun `one window alone is not the name, two in a row are`() {
        val talk = MadeUp.quiet(1.0) + MadeUp.vowel(3.0) + MadeUp.quiet(2.0)
        assertNull(listener(CountingEmbedding { it == 20 }).hear(talk))
        assertNull(listener(CountingEmbedding { it == 20 || it == 22 }).hear(talk))
        assertNotNull(listener(CountingEmbedding { it == 20 || it == 21 }).hear(talk))
    }

    @Test
    fun `no sound is handed on unless the voice is checked`() {
        val talk = MadeUp.quiet(1.0) + MadeUp.vowel(3.0) + MadeUp.quiet(2.0)
        assertNull(assertNotNull(listener(CountingEmbedding { it in 20..21 }).hear(talk)).voice)
    }

    @Test
    fun `for the voice check the last two seconds and what follows are kept, never more than eight seconds`() {
        fun kept(speech: Double) = assertNotNull(listener(CountingEmbedding { it in 30..31 }, keepsTheVoice = true).hear(MadeUp.quiet(1.0) + MadeUp.vowel(speech) + MadeUp.quiet(2.0))).voice!!
        val short = kept(5.0)
        assertTrue(short.size in 4 * WakeSpotter.SAMPLE_RATE..7 * WakeSpotter.SAMPLE_RATE, "${short.size}")
        val long = kept(30.0)
        assertTrue(long.size in NameListener.MOST_VOICE_SAMPLES - 480..NameListener.MOST_VOICE_SAMPLES, "${long.size}")
    }

    @Test
    fun `forgetting in the middle of a sentence starts afresh`() {
        val embedding = CountingEmbedding { it in 20..21 }
        val listener = listener(embedding)
        listener.hear(MadeUp.quiet(1.0) + MadeUp.vowel(0.6))
        listener.forget()
        val before = embedding.asked
        assertNull(listener.hear(MadeUp.quiet(3.0)))
        assertEquals(before, embedding.asked)
    }

    @Test
    fun `the gate lets the made-up name through, also when it is quiet`() {
        for (quieter in listOf(1, 4, 16, 32)) {
            val name = WakeSamples.clip("name").map { (it / quieter).toShort() }.toShortArray()
            val gate = SpeechGate()
            assertTrue(SpeechGate.framesIn(MadeUp.quiet(1.0) + name).map(gate::isSpeech).windowed(3).any { run -> run.all { it } }, "$quieter times quieter")
        }
        val gate = SpeechGate()
        assertFalse(SpeechGate.framesIn(MadeUp.hiss(3.0, 8000)).any(gate::isSpeech))
    }
}
