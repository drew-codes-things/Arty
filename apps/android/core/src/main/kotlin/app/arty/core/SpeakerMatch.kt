package app.arty.core

import kotlin.math.sqrt

enum class VoiceVerdict { Same, Different, NotSure }

data class SpeakerLevels(val same: Double, val different: Double, val speechSeconds: Double)

class VoiceHeard(val pieces: List<DoubleArray>, val speechSeconds: Double, val dbOverTheNoise: Double)

class VoicePrint(val model: String, val vector: DoubleArray)

object SpeakerMatch {
    const val FEWEST_SENTENCES = 5
    private const val SENTENCES_THAT_MAY_MISS = 1
    private const val LEAST_DB_OVER_THE_NOISE = 12.0

    fun unit(vector: DoubleArray): DoubleArray? {
        val length = sqrt(vector.sumOf { it * it })
        return if (length == 0.0 || !length.isFinite()) null else DoubleArray(vector.size) { vector[it] / length }
    }

    private fun middleOf(vectors: List<DoubleArray>): DoubleArray? {
        val units = vectors.map { unit(it) ?: return null }
        if (units.map { it.size }.distinct().size != 1) return null
        return unit(DoubleArray(units.first().size) { at -> units.sumOf { it[at] } })
    }

    private fun closeness(first: DoubleArray, second: DoubleArray): Double? {
        val one = unit(first) ?: return null
        val other = unit(second) ?: return null
        return if (one.size != other.size) null else one.indices.sumOf { one[it] * other[it] }
    }

    fun isLongEnough(heard: VoiceHeard, levels: SpeakerLevels): Boolean = heard.speechSeconds >= levels.speechSeconds

    fun isClearEnough(heard: VoiceHeard): Boolean = heard.dbOverTheNoise >= LEAST_DB_OVER_THE_NOISE

    fun decide(taught: VoicePrint?, heard: VoiceHeard, levels: SpeakerLevels, model: String): VoiceVerdict {
        if (taught == null || taught.model != model || !isLongEnough(heard, levels)) return VoiceVerdict.NotSure
        val whole = middleOf(heard.pieces)?.let { closeness(taught.vector, it) } ?: return VoiceVerdict.NotSure
        val pieces = heard.pieces.map { closeness(taught.vector, it) ?: return VoiceVerdict.NotSure }
        return when {
            whole <= levels.different && pieces.all { it <= levels.different } -> VoiceVerdict.Different
            whole >= levels.same && pieces.all { it > levels.different } -> VoiceVerdict.Same
            else -> VoiceVerdict.NotSure
        }
    }

    fun printFrom(sentences: List<VoiceHeard>, levels: SpeakerLevels, model: String): VoicePrint? {
        if (sentences.size < FEWEST_SENTENCES || !sentences.all { isLongEnough(it, levels) }) return null
        return middleOf(sentences.flatMap { it.pieces })?.let { VoicePrint(model, it) }
    }

    fun fitsWith(earlier: List<VoiceHeard>, sentence: VoiceHeard, levels: SpeakerLevels): Boolean =
        likeness(earlier, sentence)?.let { it > levels.different } ?: false

    private fun likeness(others: List<VoiceHeard>, sentence: VoiceHeard): Double? {
        val soFar = middleOf(others.flatMap { it.pieces }) ?: return null
        return middleOf(sentence.pieces)?.let { closeness(soFar, it) }
    }

    fun sentencesAgree(sentences: List<VoiceHeard>, levels: SpeakerLevels): Boolean {
        val halfway = (levels.same + levels.different) / 2
        return sentences.size >= FEWEST_SENTENCES && sentences.all { (likeness(sentences - it, it) ?: return false) >= halfway }
    }

    fun knowsItsOwn(sentences: List<VoiceHeard>, levels: SpeakerLevels, model: String): Boolean {
        val known = sentences.count { sentence ->
            val others = middleOf((sentences - sentence).flatMap { it.pieces })
            others != null && decide(VoicePrint(model, others), sentence, levels, model) == VoiceVerdict.Same
        }
        return sentences.size >= FEWEST_SENTENCES && known >= sentences.size - SENTENCES_THAT_MAY_MISS
    }
}
