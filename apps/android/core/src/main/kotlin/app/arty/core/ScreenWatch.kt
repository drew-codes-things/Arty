package app.arty.core

import java.text.Normalizer

object ScreenWatch {
    const val SECRET = "This screen asks for a password, PIN, code, card or identity number. Please do that step yourself."
    const val SIGN_IN = "This screen asks whether it was you who signed in. Please do that step yourself."
    const val PAYMENT = "This screen is about paying, ordering or sending money. Please do that step yourself."
    const val UNREADABLE_LETTERS = "This screen has buttons or prices in letters I can't check. Please do that step yourself."

    const val AMOUNT_SHOWN = "This screen shows an amount of money, so I press nothing on it. Please do that step yourself."

    private const val FEWEST_PAD_DIGITS = 3
    private const val ALL_DIGITS = 10
    private const val MOST_HEADING_WORDS = 6
    private const val LONGEST_CODE = 8
    private const val FEWEST_BOXES_IN_A_ROW = 3
    private const val FEWEST_WORDS_IN_A_PHRASE = 12
    private const val MOST_PRICE_BUTTON_WORDS = 3
    private val CAMEL = Regex("""(?<=\p{Ll})(?=\p{Lu})""")
    private val MARKS = Regex("""[\p{M}\p{Cf}]""")
    private val LETTERS_THAT_STAY_WHOLE = mapOf("ł" to "l", "ø" to "o", "ß" to "ss", "đ" to "d", "æ" to "ae", "œ" to "oe", "ı" to "i")
    private val PAYING = words(ScreenWords.PAYING)
    private val CONFIRMING = words(ScreenWords.CONFIRMING)
    private val SENDING = words(ScreenWords.SENDING)
    private val TOTALS = words(ScreenWords.TOTALS)
    private val MONEY_BOXES = words(ScreenWords.MONEY_BOXES)
    private val CARDS = words(ScreenWords.CARDS)
    private val SECRETS = words(ScreenWords.SECRETS)
    private val BOX_NAMES = words(ScreenWords.BOX_NAMES)
    private val PHRASES = words(ScreenWords.PHRASES)
    private val ENTRY_WORDS = words(ScreenWords.ENTRY_WORDS)
    private val YES = words(ScreenWords.YES)
    private val MONEY_NAMES = words(ScreenWords.MONEY_NAMES)
    private val IDENTITY_NUMBERS = words(ScreenWords.IDENTITY_NUMBERS)
    private val SAYS_IT_IS_ME = Regex("""(?:yes|ja|oui|si|sim|tak)\b.*\b(?:${ScreenWords.IT_IS_ME})\b.*|(?:${ScreenWords.IT_IS_ME})[.!]?""")
    private val CODE_IN_CAPITALS = Regex("""\b(?:${ScreenWords.CODES_IN_CAPITALS})[\s.:]{0,3}\p{Nd}|\p{Nd}[\s.,]{0,3}(?:${ScreenWords.CODES_IN_CAPITALS})\b""")
    private const val CODES = ScreenWords.MONEY_CODES
    private const val CURRENCY = """\p{Sc}|\d[ .,']?(?:$CODES)\b|\b(?:$CODES) ?\d"""
    private val PRICE = Regex(CURRENCY)
    private val AMOUNT = Regex("""$CURRENCY|(?<![\d.,])\d{1,3}(?:[.,' ]?\d{3})*[.,]\d{2}(?![\d.,]| ?(?:km|mi|kg|g|m|mm|cm|mb|gb|h|am|pm|%))""")
    private const val DASHES = """\-\u2013\u2014\u2212"""
    private val MONEY = Regex(
        """(?:\p{Sc}|\b(?:$CODES)(?![a-z]))[\s.:(+$DASHES]{0,3}\d|""" +
            """\d[\s.,:')$DASHES]{0,3}(?:(?:k|m|mio|mrd|mln|bn|tys)\b[\s.]{0,2})?(?:\p{Sc}|(?:$CODES)\b)|""" +
            """\d[.,:][$DASHES]{1,2}(?!\w)|\b\d{1,2} ?p\b|\bfr\.? ?\d+[.,]\d{2}\b|\d[.,]\d{2} ?fr\b""")
    private val NUMBERED_WORD = Regex("""(?:^|[\s,;])(\d{1,2})[.):]?\s?\p{L}{1,12}(?=\s*$|[\s,;]+\d)""", RegexOption.MULTILINE)
    private val DIGITS = Regex("""\p{Nd}""")
    private val POLISH_I_PAY = Regex("""\bpłac""")
    private val DIGIT_KEY = Regex("""(\d)(?:[ ,]*(?:abc|def|ghi|jkl|mno|pqrs|tuv|wxyz|\+))?""")
    private val EQUALS_KEY = Regex("""=|equals?|(?:ist )?gleich|egale?|igual|uguale|is gelijk aan|rowna sie|lika med|er lig med""")
    private val PINS_A_THING = Regex("""(?:un)?pin(?: (?:note|chat|message|conversation|post|tab|list|to \w+))?""")

    private const val FEWEST_TIME_PARTS = 2
    private const val DIGITS_IN_A_TIME_PART = 2
    private val TIME_PARTS = listOf(
        TimePart("""hours?|hrs?|stunden?|uur|uren|heures?|horas?|or[ae]|godzin\w*|timm(?:e|ar)|timer?""", highest = 24),
        TimePart("""min|mins|minut\w*""", highest = 59),
        TimePart("""sec|secs|sek|seg|se[ck]ond\w*|se[cgk]und\w*""", highest = 59),
    )

    private fun words(listed: String) = Regex("""\b(?:$listed)\b""")

    private fun withoutMarks(text: String): String = Normalizer.normalize(text, Normalizer.Form.NFKD).replace(MARKS, "")

    fun plain(text: String): String {
        val whole = withoutMarks(text).replace(CAMEL, " ").lowercase()
        val counted = whole.replace(DIGITS) { Character.digit(it.value.codePointAt(0), 10).toString() }.replace(POLISH_I_PAY, "zaplac")
        return LETTERS_THAT_STAY_WHOLE.entries.fold(counted) { done, (letter, plain) -> done.replace(letter, plain) }.replace(Regex("""\s+"""), " ").trim()
    }

    fun refusal(fields: List<ScreenField>): String? {
        val seen = fields.map(::Seen)
        return when {
            asksForASecret(seen) -> SECRET
            seen.any { it.isButton && it.saysItIsMe } -> SIGN_IN
            isAboutMoney(seen) -> PAYMENT
            hasLettersICannotCheck(seen) -> UNREADABLE_LETTERS
            else -> null
        }
    }

    fun refusalToPress(fields: List<ScreenField>): String? {
        val seen = fields.map(::Seen)
        val showsMoney = MONEY.containsMatchIn(seen.joinToString(" ") { it.label }) || seen.any { MONEY.containsMatchIn(it.everything) }
        return if (showsMoney || asksForAYesToMoney(seen)) AMOUNT_SHOWN else null
    }

    private fun asksForAYesToMoney(seen: List<Seen>): Boolean {
        val hasAYes = seen.any { it.isButton && listOf(YES, CONFIRMING, SENDING, PAYING).any { said -> said.containsMatchIn(it.name) } }
        return hasAYes && (seen.any { MONEY_NAMES.containsMatchIn(it.everything) } || CODE_IN_CAPITALS.containsMatchIn(seen.joinToString(" ") { it.asWritten }))
    }

    private class Seen(val field: ScreenField) {
        val label = plain(field.label)
        val name = plain("${field.everythingItSays} ${field.alsoThere}") + " " + plain(field.id.substringAfterLast('/').replace('_', ' '))
        val everything = "$name ${plain(field.typed)}"
        val asWritten = withoutMarks("${field.everythingItSays} ${field.alsoThere} ${field.typed}")
        val saysItIsMe get() = SAYS_IT_IS_ME.matches(label) || SAYS_IT_IS_ME.matches(plain(field.everythingItSays))
        val isButton get() = field.role == ScreenField.Role.BUTTON
        val isBox get() = field.role == ScreenField.Role.TEXT_BOX
        val isForDigitsOrShort get() = isBox && (field.takesOnlyDigits || field.mostCharacters in 1..LONGEST_CODE)
        val isUnnamed get() = isBox && "${field.everythingItSays}${field.alsoThere}".none(Char::isLetter)
        val pinsAThing get() = isButton && PINS_A_THING.matches(label)
        val isHeading get() = field.role == ScreenField.Role.TEXT && label.split(' ').size <= MOST_HEADING_WORDS
        val digit get() = DIGIT_KEY.matchEntire(label)?.groupValues?.get(1)
    }

    private fun asksForASecret(seen: List<Seen>): Boolean {
        if (seen.any { it.field.isPassword || CARDS.containsMatchIn(it.name) || PHRASES.containsMatchIn(it.name) }) return true
        if (hasABoxForACode(seen) || showsAPhrase(seen)) return true
        if (seen.any { it.isBox && listOf(SECRETS, BOX_NAMES, IDENTITY_NUMBERS).any { asked -> asked.containsMatchIn(it.name) } }) return true
        val digits = seen.mapNotNull { it.digit }.toSet().size
        val isACalculator = seen.any { EQUALS_KEY.matches(it.label) }
        if (digits == ALL_DIGITS && !isACalculator) return true
        val sayings = seen.filter { SECRETS.containsMatchIn(it.name) && !it.pinsAThing }
        return sayings.any { it.isHeading } || (sayings.isNotEmpty() && (digits >= FEWEST_PAD_DIGITS || seen.any { it.isBox }))
    }

    private fun hasABoxForACode(seen: List<Seen>): Boolean {
        val boxes = seen.filter { it.isBox }
        return (boxes.any { it.isForDigitsOrShort } && !isATimePicker(seen)) ||
            boxes.groupBy { it.label.replace(DIGITS, "") }.any { (_, alike) -> alike.size >= FEWEST_BOXES_IN_A_ROW } ||
            (boxes.any { it.isUnnamed } && seen.any { (ENTRY_WORDS.containsMatchIn(it.name) && !it.pinsAThing) || IDENTITY_NUMBERS.containsMatchIn(it.name) })
    }

    private fun isATimePicker(seen: List<Seen>): Boolean {
        val places = seen.indices.filter { seen[it].isForDigitsOrShort }
        val parts = places.zip(TIME_PARTS) { place, part -> seen[place] to part }
        if (places.size !in FEWEST_TIME_PARTS..TIME_PARTS.size || parts.any { (box, part) -> !part.fits(box) }) return false
        if (seen.any { ENTRY_WORDS.containsMatchIn(it.name) && !it.pinsAThing }) return false
        val hasColons = places.zipWithNext().all { (box, next) -> seen.subList(box + 1, next).any { it.field.role == ScreenField.Role.TEXT && it.label == ":" } }
        return hasColons || parts.all { (box, part) -> part.names.containsMatchIn(box.name) }
    }

    private class TimePart(names: String, private val highest: Int) {
        val names = words(names)

        fun fits(box: Seen): Boolean =
            box.field.mostCharacters <= DIGITS_IN_A_TIME_PART && (box.field.typed.isEmpty() || plain(box.field.typed).toIntOrNull() in 0..highest)
    }

    private fun showsAPhrase(seen: List<Seen>): Boolean {
        val numbers = NUMBERED_WORD.findAll(seen.joinToString("\n") { it.label }).map { it.groupValues[1].toInt() }.toSet()
        return numbers.containsAll((1..FEWEST_WORDS_IN_A_PHRASE).toList())
    }

    private fun isAboutMoney(seen: List<Seen>): Boolean {
        val paying = seen.filter { PAYING.containsMatchIn(it.everything) }
        val confirms = seen.any { it.isButton && CONFIRMING.containsMatchIn(it.name) }
        return when {
            paying.any { it.isButton } || seen.any { it.isBox && MONEY_BOXES.containsMatchIn(it.name) } -> true
            paying.any { it.isHeading } && confirms -> true
            seen.any { it.isButton && it.label.split(' ').size <= MOST_PRICE_BUTTON_WORDS && PRICE.containsMatchIn(it.label) } -> true
            !showsAnAmount(seen) -> false
            else -> paying.isNotEmpty() || confirms || seen.any { TOTALS.containsMatchIn(it.everything) || sendsAnAmount(it) }
        }
    }

    private fun showsAnAmount(seen: List<Seen>): Boolean = AMOUNT.containsMatchIn(seen.joinToString(" ") { it.everything })

    private fun sendsAnAmount(seen: Seen): Boolean = seen.isButton && SENDING.containsMatchIn(seen.name) && AMOUNT.containsMatchIn(seen.name)

    private fun hasLettersICannotCheck(seen: List<Seen>): Boolean =
        seen.any { it.isButton && hasOtherLetters(it.name) } || (showsAnAmount(seen) && seen.any { hasOtherLetters(it.everything) })

    private fun hasOtherLetters(text: String): Boolean =
        text.split(' ').any { word -> word.codePoints().anyMatch { Character.isLetter(it) && !isLatin(it) } && !isOneGreekLetter(word) }

    private fun isLatin(letter: Int): Boolean = Character.UnicodeScript.of(letter) == Character.UnicodeScript.LATIN

    private fun isOneGreekLetter(word: String): Boolean = word.length == 1 && Character.UnicodeScript.of(word.codePointAt(0)) == Character.UnicodeScript.GREEK
}
