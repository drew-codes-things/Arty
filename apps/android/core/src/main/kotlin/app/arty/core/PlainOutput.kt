package app.arty.core

object PlainOutput {
    private const val MOST_LINES = 400
    private const val TAB = "    "
    private const val TAKEN_OUT = "[…]"
    const val CLEANED_NOTE = "Terminal codes or unseen characters were taken out"
    private val TERMINAL_CODE = Regex(
        "(?:\u001B]|\u009D)[^\u0007\u001B\u009C\\n]*+(?:\u0007|\u001B\\\\|\u009C)?" +
            "|(?:\u001B\\[|\u009B)[0-?]*+[ -/]*+[@-~]?" +
            "|\u001B[PX^_][^\u001B\\n]*+(?:\u001B\\\\)?" +
            "|\u001B[ -/]*+[0-~]?",
    )
    private val COLOUR_CODE = Regex("(?:\u001B\\[|\u009B)[0-9;:]*[mK]")
    private val LINE_END = Regex("\r\n?|[\u2028\u2029\u0085]")

    fun clean(text: String): String = written(withoutCodes(text)).trim('\n')

    fun written(text: String): String = HiddenText.marked(text).replace("\t", TAB)

    fun asked(text: String, look: TextLook = TextLook.PLAIN): StepText = StepText(written(text), look, hiddenNote = HiddenText.noteFor(text)).held()

    fun cameBack(text: String, look: TextLook = TextLook.PLAIN): StepText {
        val note = if (TERMINAL_CODE.containsMatchIn(text)) CLEANED_NOTE else HiddenText.noteFor(withoutCodes(text))
        return StepText(clean(text), look, hiddenNote = note).held()
    }

    private fun withoutCodes(text: String): String =
        TERMINAL_CODE.replace(text) { if (COLOUR_CODE.matches(it.value)) "" else TAKEN_OUT }.replace(LINE_END, "\n")

    private fun StepText.held(): StepText {
        val lines = text.split("\n")
        val over = maxOf(0, lines.size - MOST_LINES)
        return if (over == 0) this else copy(text = lines.take(MOST_LINES).joinToString("\n")).alsoCut(true, over)
    }
}

enum class TextLook { PLAIN, COMMAND, CHANGES }

data class StepText(
    val text: String,
    val look: TextLook = TextLook.PLAIN,
    val isCut: Boolean = false,
    val linesLeftOut: Int = 0,
    val hiddenNote: String? = null,
) {
    val leftOutNote: String? get() = when {
        !isCut -> null
        linesLeftOut <= 0 -> "The end was left out"
        linesLeftOut == 1 -> "1 more line was left out"
        else -> "$linesLeftOut more lines were left out"
    }

    fun alsoCut(isShort: Boolean, lines: Int): StepText = copy(isCut = isCut || isShort, linesLeftOut = linesLeftOut + lines)

    fun shortened(): ShortText {
        val lines = text.split("\n")
        val few = lines.take(FEW_LINES).joinToString("\n")
        val shown = if (few.length <= FEW_CHARS) few else few.substring(0, wholeLetterEnd(few, FEW_CHARS))
        if (text.length - shown.length <= SPARE_CHARS && lines.size <= FEW_LINES + 1) return ShortText(text, null)
        return ShortText(shown.trimEnd(), if (lines.size == 1) "Show the whole line" else "Show all ${lines.size} lines")
    }

    private fun wholeLetterEnd(text: String, end: Int): Int = if (text[end - 1].isHighSurrogate()) end - 1 else end

    private companion object {
        const val FEW_LINES = 8
        const val FEW_CHARS = 600
        const val SPARE_CHARS = 80
    }
}

data class ShortText(val text: String, val showAll: String?)
