package app.arty.core

import kotlin.math.exp
import kotlin.math.max

fun interface WakeEmbedding : AutoCloseable {
    fun framesOf(samples: FloatArray): Array<FloatArray>

    override fun close() = Unit
}

class WakeClassifier(parts: Map<String, NumpyArray>) {
    private val mean = parts.getValue("mean").values
    private val scale = parts.getValue("scale").values
    private val hiddenWeights = parts.getValue("hidden_weights").values
    private val hiddenBias = parts.getValue("hidden_bias").values
    private val outputWeights = parts.getValue("output_weights").values
    private val outputBias = parts.getValue("output_bias").values[0]

    init {
        require(mean.size == WakeSpotter.WINDOW_FRAMES * WakeSpotter.EMBEDDING_SIZE && scale.size == mean.size) { "the name model has another window" }
        require(hiddenWeights.size == mean.size * hiddenBias.size && outputWeights.size == hiddenBias.size) { "the parts of the name model don't fit each other" }
    }

    fun probability(window: List<FloatArray>): Float {
        val hidden = hiddenBias.copyOf()
        window.forEachIndexed { row, frame ->
            frame.forEachIndexed { column, value ->
                val at = row * WakeSpotter.EMBEDDING_SIZE + column
                val scaled = (value - mean[at]) / scale[at]
                for (unit in hidden.indices) hidden[unit] += scaled * hiddenWeights[at * hidden.size + unit]
            }
        }
        val logit = hidden.indices.fold(outputBias) { sum, unit -> sum + max(0f, hidden[unit]) * outputWeights[unit] }
        return 1 / (1 + exp(-logit))
    }
}

class WakeSpotter(private val embedding: WakeEmbedding, private val classifier: WakeClassifier) : AutoCloseable {
    override fun close() = embedding.close()

    fun score(samples: ShortArray): Float {
        val lead = LEAD_SAMPLES + max(0, FIRST_FRAME_SAMPLES - samples.size)
        val frames = embedding.framesOf(FloatArray(lead + samples.size) { if (it < lead) 0f else loudness(samples[it - lead]) })
        return frames.asList().windowed(WINDOW_FRAMES).maxOf(classifier::probability)
    }

    inner class Stream {
        private val waiting = FloatArray(LEAD_SAMPLES + STEP_SAMPLES)
        private var filled = LEAD_SAMPLES
        private val frames = ArrayDeque<FloatArray>()

        fun add(samples: ShortArray): List<Float> {
            val scores = mutableListOf<Float>()
            for (sample in samples) {
                waiting[filled++] = loudness(sample)
                if (filled == waiting.size) scores += judge()
            }
            if (filled >= FIRST_FRAME_SAMPLES + (STEP_FRAMES - 1) * FRAME_HOP_SAMPLES) scores += judge()
            return scores
        }

        fun finish(): List<Float> = if (filled >= FIRST_FRAME_SAMPLES) judge() else emptyList()

        private fun judge(): List<Float> {
            val count = (filled - FIRST_FRAME_SAMPLES) / FRAME_HOP_SAMPLES + 1
            val found = embedding.framesOf(waiting.copyOf(FIRST_FRAME_SAMPLES + (count - 1) * FRAME_HOP_SAMPLES))
            val used = count * FRAME_HOP_SAMPLES
            waiting.copyInto(waiting, 0, used, filled)
            filled -= used
            return found.mapNotNull(::scoreWith)
        }

        private fun scoreWith(frame: FloatArray): Float? {
            frames.addLast(frame)
            if (frames.size > WINDOW_FRAMES) frames.removeFirst()
            return if (frames.size == WINDOW_FRAMES) classifier.probability(frames) else null
        }
    }

    companion object {
        const val SAMPLE_RATE = 16_000
        const val EMBEDDING_SIZE = 96
        const val WINDOW_FRAMES = 16
        const val FIRST_FRAME_SAMPLES = 12_400
        const val FRAME_HOP_SAMPLES = 1_280
        const val LEAD_SAMPLES = (WINDOW_FRAMES - 1) * FRAME_HOP_SAMPLES
        const val WINDOW_SAMPLES = LEAD_SAMPLES + FIRST_FRAME_SAMPLES
        const val THRESHOLD = 0.5f
        private const val STEP_FRAMES = 4
        private const val STEP_SAMPLES = STEP_FRAMES * FRAME_HOP_SAMPLES
        private const val FULL_SCALE = 32_768f

        fun loudness(sample: Short): Float = sample / FULL_SCALE
    }
}
