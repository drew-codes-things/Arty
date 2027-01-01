package app.arty.core

import kotlin.math.max
import kotlin.math.sqrt

class SpeechGate {
    private var noise = QUIETEST

    fun isSpeech(frame: ShortArray): Boolean {
        val loudness = loudnessOf(frame)
        val isLoud = loudness >= max(LEAST_LOUDNESS, noise * TIMES_THE_NOISE)
        noise = if (loudness < noise) max(QUIETEST, noise + (loudness - noise) * FALLS_BY) else noise * RISES_BY
        return isLoud && isVoiced(frame)
    }

    private fun loudnessOf(frame: ShortArray): Float = sqrt(frame.fold(0.0) { sum, sample -> sum + sample.toDouble() * sample } / frame.size).toFloat()

    private fun isVoiced(frame: ShortArray): Boolean {
        val coarse = FloatArray(frame.size / COARSER) { at -> (0 until COARSER).fold(0f) { sum, next -> sum + frame[at * COARSER + next] } }
        val middle = coarse.average().toFloat()
        for (at in coarse.indices) coarse[at] -= middle
        return (SHORTEST_PITCH..LONGEST_PITCH).any { likeness(coarse, it) >= VOICED }
    }

    private fun likeness(samples: FloatArray, lag: Int): Float {
        var together = 0f
        var first = 0f
        var second = 0f
        for (at in 0 until samples.size - lag) {
            together += samples[at] * samples[at + lag]
            first += samples[at] * samples[at]
            second += samples[at + lag] * samples[at + lag]
        }
        val size = sqrt(first * second)
        return if (size == 0f) 0f else together / size
    }

    companion object {
        const val FRAME_SAMPLES = 480
        const val FRAME_MS = 30
        private const val QUIETEST = 10f
        private const val LEAST_LOUDNESS = 40f
        private const val TIMES_THE_NOISE = 2f
        private const val FALLS_BY = 0.2f
        private const val RISES_BY = 1.005f
        private const val COARSER = 4
        private const val SHORTEST_PITCH = 10
        private const val LONGEST_PITCH = 50
        private const val VOICED = 0.6f

        fun framesIn(samples: ShortArray): List<ShortArray> =
            (0..samples.size - FRAME_SAMPLES step FRAME_SAMPLES).map { samples.copyOfRange(it, it + FRAME_SAMPLES) }
    }
}
