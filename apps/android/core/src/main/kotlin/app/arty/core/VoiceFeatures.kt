package app.arty.core

import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.ln1p
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

object VoiceFeatures {
    const val MEL_BINS = 80
    private const val WINDOW_SAMPLES = WakeSpotter.SAMPLE_RATE * 25 / 1000
    private const val STEP_SAMPLES = WakeSpotter.SAMPLE_RATE * 10 / 1000
    private const val FFT_SIZE = 512
    private const val PREEMPHASIS = 0.97
    private const val LOWEST_HZ = 20.0
    private const val LEAST_ENERGY = 1.1920928955078125e-7
    private const val HAMMING_MIDDLE = 0.54
    private const val HAMMING_SWING = 0.46
    private const val MEL_SCALE = 1127.0
    private const val MEL_CORNER_HZ = 700.0

    private val window = DoubleArray(WINDOW_SAMPLES) { HAMMING_MIDDLE - HAMMING_SWING * cos(2 * PI * it / (WINDOW_SAMPLES - 1)) }
    private val filters = melFilters()

    private fun melOf(hertz: Double) = MEL_SCALE * ln1p(hertz / MEL_CORNER_HZ)

    private fun melFilters(): List<DoubleArray> {
        val lowest = melOf(LOWEST_HZ)
        val step = (melOf(WakeSpotter.SAMPLE_RATE / 2.0) - lowest) / (MEL_BINS + 1)
        return (1..MEL_BINS).map { filter ->
            val middle = lowest + filter * step
            DoubleArray(FFT_SIZE / 2 + 1) { bin ->
                val mel = melOf(bin * WakeSpotter.SAMPLE_RATE.toDouble() / FFT_SIZE)
                max(0.0, min(mel - (middle - step), middle + step - mel) / step)
            }
        }
    }

    fun of(samples: ShortArray): Array<FloatArray> {
        val rows = (0..samples.size - WINDOW_SAMPLES step STEP_SAMPLES).map { energies(samples, it) }
        val means = DoubleArray(MEL_BINS) { bin -> rows.sumOf { it[bin] } / rows.size }
        return Array(rows.size) { row -> FloatArray(MEL_BINS) { bin -> (rows[row][bin] - means[bin]).toFloat() } }
    }

    private fun energies(samples: ShortArray, start: Int): DoubleArray {
        val middle = (start until start + WINDOW_SAMPLES).sumOf { samples[it].toDouble() } / WINDOW_SAMPLES
        val real = DoubleArray(FFT_SIZE)
        for (at in 0 until WINDOW_SAMPLES) {
            val now = samples[start + at] - middle
            val before = samples[start + max(0, at - 1)] - middle
            real[at] = (now - PREEMPHASIS * before) * window[at]
        }
        val powers = powersOf(real)
        return DoubleArray(MEL_BINS) { bin -> ln(max(LEAST_ENERGY, powers.indices.sumOf { powers[it] * filters[bin][it] })) }
    }

    private fun powersOf(real: DoubleArray): DoubleArray {
        val imaginary = DoubleArray(real.size)
        reorder(real)
        var half = 1
        while (half < real.size) {
            join(real, imaginary, half)
            half *= 2
        }
        return DoubleArray(real.size / 2 + 1) { real[it] * real[it] + imaginary[it] * imaginary[it] }
    }

    private fun reorder(values: DoubleArray) {
        val shift = Integer.numberOfLeadingZeros(values.size) + 1
        for (at in values.indices) {
            val other = Integer.reverse(at) ushr shift
            if (other > at) values[at] = values[other].also { values[other] = values[at] }
        }
    }

    private fun join(real: DoubleArray, imaginary: DoubleArray, half: Int) {
        for (turn in 0 until half) {
            val across = cos(PI * turn / half)
            val down = -sin(PI * turn / half)
            for (upper in turn until real.size step 2 * half) {
                val lower = upper + half
                val turnedReal = real[lower] * across - imaginary[lower] * down
                val turnedImaginary = real[lower] * down + imaginary[lower] * across
                real[lower] = real[upper] - turnedReal
                imaginary[lower] = imaginary[upper] - turnedImaginary
                real[upper] += turnedReal
                imaginary[upper] += turnedImaginary
            }
        }
    }
}
