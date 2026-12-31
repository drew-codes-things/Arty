package app.arty.core

enum class ShellTone { PLAIN, PROGRAM, QUOTED, VARIABLE, QUIET }

data class ShellPart(val text: String, val tone: ShellTone)

object ShellColours {
    private const val STARTS_A_COMMAND = "\n;|&("
    private const val ENDS_A_WORD = " \n;|&()<>\"'$"
    private val SETS_A_VALUE = Regex("[A-Za-z_][A-Za-z0-9_]*=.*")

    fun parts(command: String): List<ShellPart> {
        val parts = mutableListOf<ShellPart>()
        var at = 0
        var isProgramNext = true
        var isWordStart = true
        while (at < command.length) {
            val letter = command[at]
            val end = when {
                letter == '\'' || letter == '"' -> endOfQuote(command, at)
                letter == '$' -> endOfVariable(command, at)
                letter == '#' && isWordStart -> endOf(command, at) { it == '\n' }
                letter in ENDS_A_WORD -> at + 1
                else -> endOf(command, at) { it in ENDS_A_WORD }
            }
            val text = command.substring(at, end)
            val isWord = letter !in ENDS_A_WORD
            val setsAValue = isWord && SETS_A_VALUE.matches(text)
            val tone = when {
                letter == '\'' || letter == '"' -> ShellTone.QUOTED
                letter == '$' && text.length > 1 -> ShellTone.VARIABLE
                letter == '#' && isWordStart || letter == '-' && isWordStart -> ShellTone.QUIET
                isWord && isWordStart && isProgramNext && !setsAValue -> ShellTone.PROGRAM
                else -> ShellTone.PLAIN
            }
            isProgramNext = letter in STARTS_A_COMMAND || isProgramNext && (letter == ' ' || setsAValue)
            isWordStart = letter in STARTS_A_COMMAND || letter in " )<>"
            add(parts, text, tone)
            at = end
        }
        return parts
    }

    private fun add(parts: MutableList<ShellPart>, text: String, tone: ShellTone) {
        val last = parts.lastOrNull()
        if (last?.tone == tone) parts[parts.lastIndex] = ShellPart(last.text + text, tone) else parts += ShellPart(text, tone)
    }

    private inline fun endOf(text: String, start: Int, isEnd: (Char) -> Boolean): Int {
        var at = start + 1
        while (at < text.length && !isEnd(text[at])) at++
        return at
    }

    private fun endOfQuote(text: String, start: Int): Int {
        val quote = text[start]
        var at = start + 1
        while (at < text.length && text[at] != quote) at += if (quote == '"' && text[at] == '\\') 2 else 1
        return minOf(at + 1, text.length)
    }

    private fun endOfVariable(text: String, start: Int): Int {
        if (text.getOrNull(start + 1) == '{') return minOf(endOf(text, start) { it == '}' || it == '\n' } + 1, text.length)
        return endOf(text, start) { !it.isLetterOrDigit() && it != '_' }
    }
}
