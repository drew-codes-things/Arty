package app.arty.core

object HiddenText {
    const val NOTE = "This holds hidden characters. They are shown as marks like ^[ or [U+202E]."
    private const val CARET_SHIFT = 0x40
    private const val LAST_CARET = 0x1F
    private const val DELETE = 0x7F
    private const val JOINER = 0x200D
    private const val NON_JOINER = 0x200C
    private const val LETTERS_OF_ONE_SCRIPT = 0x80
    private const val FLAG = 0x1F3F4
    private const val FIRST_TAG = 0xE0000
    private const val LAST_TAG = 0xE007F
    private const val FLAG_ENDING_LENGTH = 6
    private const val ENCLOSING_KEYCAP = 0x20E3
    private const val NOTHING = -1
    private val PICTURE_STYLES = 0xFE0E..0xFE0F
    private val SKIN_TONES = 0x1F3FB..0x1F3FF
    private val PICTURES_AMONG_LETTERS = setOf(0x203C, 0x2049, 0x2139, 0x3030)
    private val MARK_TYPES = setOf(Character.NON_SPACING_MARK, Character.COMBINING_SPACING_MARK, Character.ENCLOSING_MARK).map { it.toInt() }.toSet()
    private val CURSIVE = listOf(0x0600..0x077F, 0x08A0..0x08FF)
    private val WITH_BOTH_JOINERS = listOf(0x0700..0x074F, 0x0900..0x0DFF, 0x1000..0x109F, 0x1780..0x17B3, 0x17B6..0x17FF).flatten().toSet()
    private val FLAG_ENDINGS = setOf("gbeng", "gbsct", "gbwls").map { region -> region.map { FIRST_TAG + it.code } + LAST_TAG }.toSet()
    private val KEYCAPS = "0123456789#*".map { it.code }.toSet()
    private val WRITTEN_SPACES = setOf('\n'.code, '\t'.code)
    private val UNSEEN_TYPES = setOf(Character.CONTROL, Character.FORMAT, Character.PRIVATE_USE, Character.SURROGATE,
        Character.LINE_SEPARATOR, Character.PARAGRAPH_SEPARATOR).map { it.toInt() }.toSet()
    private val SYMBOL_TYPES = setOf(Character.OTHER_SYMBOL, Character.MATH_SYMBOL).map { it.toInt() }.toSet()
    private val LOOKS_BLANK = listOf(0x034F..0x034F, 0x115F..0x1160, 0x17B4..0x17B5, 0x180B..0x180F, 0x2065..0x2065, 0x2800..0x2800,
        0x3164..0x3164, 0xFDD0..0xFDEF, 0xFE00..0xFE0F, 0xFFA0..0xFFA0, 0xFFF0..0xFFFB, 0xFFFE..0xFFFF, 0x16FE4..0x16FE4,
        0x1D159..0x1D159, 0xE0000..0xE0FFF)

    fun marked(text: String): String {
        val letters = text.codePoints().toArray()
        val shown = StringBuilder(text.length)
        letters.forEachIndexed { index, letter ->
            if (isHidden(letters, index)) shown.append(markOf(letter)) else shown.appendCodePoint(letter)
        }
        return shown.toString()
    }

    fun isIn(text: String): Boolean {
        val letters = text.replace("\r\n", "\n").codePoints().toArray()
        return letters.indices.any { isHidden(letters, it) }
    }

    fun noteFor(vararg texts: String): String? = NOTE.takeIf { texts.any(::isIn) }

    private fun isHidden(letters: IntArray, index: Int): Boolean {
        val letter = letters[index]
        if (letter in WRITTEN_SPACES) return false
        val isUnseen = Character.getType(letter) in UNSEEN_TYPES || LOOKS_BLANK.any { letter in it }
        if (!isUnseen) return false
        val before = letters.getOrElse(index - 1) { NOTHING }
        val after = letters.getOrElse(index + 1) { NOTHING }
        return !isPartOfPicture(letter, before, after) && !isBetweenLetters(letter, before, after) && !isPartOfFlag(letters, index)
    }

    private fun isBetweenLetters(letter: Int, before: Int, after: Int): Boolean = when {
        letter != JOINER && letter != NON_JOINER -> false
        !isLetter(before) || !isLetter(after) -> false
        before in WITH_BOTH_JOINERS && after in WITH_BOTH_JOINERS -> before / LETTERS_OF_ONE_SCRIPT == after / LETTERS_OF_ONE_SCRIPT
        else -> letter == NON_JOINER && isCursive(before) && isCursive(after)
    }

    private fun isLetter(letter: Int): Boolean = letter != NOTHING && (Character.isLetter(letter) || Character.getType(letter) in MARK_TYPES)

    private fun isCursive(letter: Int): Boolean = CURSIVE.any { letter in it }

    private fun isPartOfFlag(letters: IntArray, index: Int): Boolean {
        val flag = (index - 1 downTo maxOf(0, index - FLAG_ENDING_LENGTH)).firstOrNull { letters[it] == FLAG } ?: return false
        val end = flag + 1 + FLAG_ENDING_LENGTH
        return end <= letters.size && letters.slice(flag + 1 until end) in FLAG_ENDINGS
    }

    private fun isPartOfPicture(letter: Int, before: Int, after: Int): Boolean = when (letter) {
        in PICTURE_STYLES -> isPicture(before) || (before in KEYCAPS && after == ENCLOSING_KEYCAP)
        JOINER -> (isPicture(before) || before in PICTURE_STYLES || before in SKIN_TONES) && isPicture(after)
        else -> false
    }

    private fun isPicture(letter: Int): Boolean =
        letter > DELETE && (letter in PICTURES_AMONG_LETTERS || (Character.getType(letter) in SYMBOL_TYPES && LOOKS_BLANK.none { letter in it }))

    private fun markOf(letter: Int): String =
        if (letter <= LAST_CARET || letter == DELETE) "^${(letter xor CARET_SHIFT).toChar()}" else "[U+%04X]".format(letter)
}
