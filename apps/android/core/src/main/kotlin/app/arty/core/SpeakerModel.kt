package app.arty.core

import kotlin.math.log10
import kotlin.math.max

fun interface VoiceEmbedding : AutoCloseable {
    fun vectorOf(features: Array<FloatArray>): FloatArray

    override fun close() = Unit
}

object SpeakerModelCard {
    const val FILE = "voxceleb_CAM++_LM.onnx"
    const val SHA256 = "1068e4ac3a76bb9c769e6816ef30bf89363f6e966f1d938210cb8ed4038f8e93"
    const val BYTES = 29_292_449L
    const val NAME = "wespeaker-voxceleb-campplus-LM $SHA256"
    val LEVELS = SpeakerLevels(same = 0.57, different = 0.26, speechSeconds = 2.0)
}

class SpeakerModel(private val embedding: VoiceEmbedding) : AutoCloseable {
    private var isClosed = false

    @Synchronized
    override fun close() {
        if (!isClosed) embedding.close()
        isClosed = true
    }

    @Synchronized
    fun listen(samples: ShortArray): VoiceHeard {
        if (isClosed) return VoiceHeard(emptyList(), 0.0, 0.0)
        val frames = SpeechGate.framesIn(samples)
        val spoken = spokenFrames(frames)
        if (spoken.isEmpty()) return VoiceHeard(emptyList(), 0.0, 0.0)
        val talk = samples.copyOfRange(spoken.first() * SpeechGate.FRAME_SAMPLES, (spoken.last() + 1) * SpeechGate.FRAME_SAMPLES)
        return VoiceHeard(piecesOf(talk).map(::vectorOf), spoken.size * SpeechGate.FRAME_MS / MS_PER_SECOND, dbOverTheNoise(frames))
    }

    private fun spokenFrames(frames: List<ShortArray>): List<Int> {
        val gate = SpeechGate()
        val voiced = frames.map(gate::isSpeech)
        return frames.indices.filter { at -> (max(0, at - FRAMES_AROUND_A_VOWEL)..minOf(frames.lastIndex, at + FRAMES_AROUND_A_VOWEL)).any { voiced[it] } }
    }

    private fun vectorOf(piece: ShortArray): DoubleArray {
        val filled = piece.copyOf(max(piece.size, FEWEST_SAMPLES))
        return embedding.vectorOf(VoiceFeatures.of(filled)).let { found -> DoubleArray(found.size) { found[it].toDouble() } }
    }

    companion object {
        private const val PIECE_SAMPLES = 2 * WakeSpotter.SAMPLE_RATE
        private const val FEWEST_SAMPLES = 12_400
        private const val FRAMES_AROUND_A_VOWEL = 5
        private const val MS_PER_SECOND = 1000.0
        private const val QUIETEST_SHARE = 0.1
        private const val LEAST_POWER = 1.0

        fun piecesOf(samples: ShortArray): List<ShortArray> {
            val count = max(1, samples.size / PIECE_SAMPLES)
            val longer = samples.size % count
            var start = 0
            return List(count) { at ->
                val size = samples.size / count + if (at < longer) 1 else 0
                samples.copyOfRange(start, start + size).also { start += size }
            }
        }

        fun dbOverTheNoise(frames: List<ShortArray>): Double {
            val powers = frames.map { frame -> frame.sumOf { it.toDouble() * it } / frame.size }.sorted()
            val place = QUIETEST_SHARE * powers.lastIndex
            val below = powers[place.toInt()]
            val above = powers[minOf(place.toInt() + 1, powers.lastIndex)]
            val noise = max(LEAST_POWER, below + (above - below) * (place - place.toInt()))
            return 10 * log10(max(LEAST_POWER, powers.average() - noise) / noise)
        }
    }
}
