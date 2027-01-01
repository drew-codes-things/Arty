package app.arty.core

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.CRC32
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class WakeSpotterTest {
    private fun scoreIn(name: String) = WakeSamples.facts.getJSONObject(name).getDouble("score").toFloat()

    @Test
    fun `every clip gets the score the room speaker gives it`() {
        for (name in WakeSamples.names) {
            val score = WakeSpotter(RecordedEmbedding(name), WakeSamples.classifier).score(WakeSamples.clip(name))
            assertTrue(abs(score - scoreIn(name)) < 0.001f, "$name: $score here, ${scoreIn(name)} in the room")
        }
        assertTrue(scoreIn("name") > 0.99f && scoreIn("talk") < 0.01f)
    }

    @Test
    fun `the model gets the very samples the room speaker gives it`() {
        for (name in WakeSamples.names) {
            var given = FloatArray(0)
            val frames = WakeSamples.framesOf(name)
            WakeSpotter({ given = it; frames }, WakeSamples.classifier).score(WakeSamples.clip(name))
            val bytes = ByteBuffer.allocate(given.size * Float.SIZE_BYTES).order(ByteOrder.LITTLE_ENDIAN).also { it.asFloatBuffer().put(given) }.array()
            assertEquals(WakeSamples.facts.getJSONObject(name).getLong("crc"), CRC32().apply { update(bytes) }.value, name)
        }
    }

    @Test
    fun `heard bit by bit a clip gets the same best score as in one piece`() {
        for (name in WakeSamples.names - "short") {
            val embedding = RecordedEmbedding(name)
            val stream = WakeSpotter(embedding, WakeSamples.classifier).Stream()
            val scores = SpeechGate.framesIn(WakeSamples.clip(name) + ShortArray(0)).flatMap(stream::add)
            val rest = WakeSamples.clip(name).let { it.copyOfRange(it.size - it.size % SpeechGate.FRAME_SAMPLES, it.size) }
            val best = (scores + stream.add(rest) + stream.finish()).max()
            assertTrue(abs(best - scoreIn(name)) < 0.001f, "$name: $best in bits, ${scoreIn(name)} in the room")
            assertTrue(embedding.asked.max() < WakeSpotter.WINDOW_SAMPLES, "$name: ${embedding.asked}")
        }
    }
}
