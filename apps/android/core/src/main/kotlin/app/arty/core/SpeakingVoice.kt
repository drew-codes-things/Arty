package app.arty.core

import org.json.JSONObject

data class VoiceChoice(val voice: String, val choices: List<String>) {
    val isOffered: Boolean get() = choices.size > 1

    val label: String get() = "Voice: ${NAMES[voice] ?: voice}"

    val other: String get() = choices[(choices.indexOf(voice) + 1) % choices.size]

    companion object {
        const val SAVED = "Arty uses this voice from the next answer on."
        private val NAMES = mapOf("british" to "British", "american" to "American")

        fun fromJson(json: JSONObject): VoiceChoice {
            val plain = PlainJson.readObject(json)
            return VoiceChoice(plain.text("voice"), plain.texts("choices"))
        }
    }
}

object SpeechPieces {
    private const val LONGEST = 80
    private const val LONGEST_OPENING = 60
    private const val SHORTEST_OPENING = 20
    private val GAP = Regex("""(?<=[.!?])\s+|(?<=[.!?][)"'\u201d\u2019])\s+|\n+""")

    fun of(text: String, isTheStart: Boolean): List<String> {
        val sentences = text.trim().split(GAP)
        val first = if (isTheStart) openingOf(sentences.first()) else listOf(sentences.first())
        return (first + sentences.drop(1)).flatMap(::inShortPieces).filter { piece -> piece.any(Char::isLetterOrDigit) }
    }

    private fun openingOf(sentence: String): List<String> {
        if (sentence.length <= LONGEST_OPENING) return listOf(sentence)
        val end = cutIn(sentence, LONGEST_OPENING)
        return listOf(sentence.take(end), sentence.drop(end).trim())
    }

    private fun inShortPieces(sentence: String): List<String> {
        val pieces = mutableListOf<String>()
        var rest = sentence
        while (rest.length > LONGEST) {
            val end = cutIn(rest, LONGEST)
            pieces += rest.take(end).trim()
            rest = rest.drop(end).trim()
        }
        return pieces + rest
    }

    private fun cutIn(text: String, most: Int): Int {
        val comma = text.lastIndexOf(", ", most - 1)
        if (comma >= SHORTEST_OPENING) return comma + 1
        return text.lastIndexOf(' ', most).takeIf { it > 0 } ?: most
    }
}
