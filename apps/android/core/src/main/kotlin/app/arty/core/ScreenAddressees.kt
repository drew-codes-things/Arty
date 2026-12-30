package app.arty.core

data class ScreenAddressees(val names: List<String>, val isEveryoneSeen: Boolean) {
    fun inWords(app: String, isSent: Boolean): String = when {
        isEveryoneSeen && isSent -> "Send to ${names.joinToString(", ")} in $app"
        isEveryoneSeen -> "The message goes to ${names.joinToString(", ")}"
        names.isEmpty() -> "Arty can't see who this message goes to. $PLEASE_CHECK"
        else -> "Arty can't see everyone this message goes to, only ${names.joinToString(", ")}. $PLEASE_CHECK"
    }

    companion object {
        private const val PLEASE_CHECK = "Please check it before you press Allow."
        private const val TO = """to|an|aan|a|para|pour|per|do|till|til|(?:to |add )?recipients?|send to|destinataires?|destinatari(?:o|os|i)?|ontvangers?|adresa(?:t|ci)|mottagare|modtagere?|mottakere?"""
        private const val COPY = """cc|bcc|cc ?/ ?bcc|cci|cco|ccn|kopie|blindkopie|kopia|kopi|dw|udw"""
        private const val SUBJECT = """subject|betreff|onderwerp|objet|sujet|asunto|oggetto|assunto|temat|amne|emne"""
        private const val FROM = """from|von|van|de|da|od|fran|fra"""
        private val WHO_IT_GOES_TO = Regex("(?:$TO) ?:?")
        private val WHO_GETS_A_COPY = Regex("(?:$COPY) ?:?")
        private val THE_SUBJECT = Regex("(?:$SUBJECT) ?:?")
        private val ANOTHER_PART = Regex("(?:$SUBJECT|$FROM)(?: ?:.*)?")
        private val PART_WITH_A_NAME = Regex("""\s*([^:@]{1,20}):\s*(\S.*)""")
        private val ADDRESS = Regex("""\S+@\S+|\+?\d[\d ()/-]{5,}""")
        private val NO_NAME = Regex("""(?:add|show|hide|expand|collapse|more|less|remove|clear|edit|send|attach|back|close|contacts?|$COPY)\b.*""")
        private val BETWEEN_NAMES = Regex("[,;\n]")
        private val NEW_MESSAGE = Regex(
            """compose(?: \w+)?|(?:new|neue|nieuwe?|nouveau|nouvel|nueva|nuevo|nuov[oa]|nov[oa]|now[aye]|nytt?) (?:message|text|chat|conversation|e-?mail|mail|nachricht|bericht|""" +
                """mensaje|correo|messaggio|mensagem|wiadomosc|meddelande|mejl|besked|meddelelse|melding|e-?post\w*)|draft|verfassen|entwurf|opstellen|concept|""" +
                """rediger|brouillon|redactar|borrador|scrivi|bozza|escrever|rascunho|utworz|szkic|skriv|utkast|kladde""")

        fun of(screen: ScreenSeen, steps: List<ScreenStep>, whatIsOpen: String): ScreenAddressees? {
            if (!isAMessageWritten(screen, steps)) return null
            val top = afterTyping(screen, steps).takeWhile { !isAnotherBox(it) }
            val to = top.indices.filter { isPart(top[it], WHO_IT_GOES_TO) }.map { namesAt(top, it) }
            val copies = top.indices.filter { isPart(top[it], WHO_GETS_A_COPY) }.map { namesAt(top, it) }
            val isAMail = copies.isNotEmpty() || screen.fields.any { it.role == ScreenField.Role.TEXT_BOX && isPart(it, THE_SUBJECT) } ||
                whatIsOpen.split(", ").any { NEW_MESSAGE.matches(ScreenWatch.plain(it)) }
            val hasABoxForIt = top.any { it.role == ScreenField.Role.TEXT_BOX && isPart(it, WHO_IT_GOES_TO) }
            if (!isAMail && !hasABoxForIt) return null
            return ScreenAddressees((to + copies).flatten().distinct(), to.isNotEmpty() && to.all { it.isNotEmpty() } && !hasAnUnclearButton(top))
        }

        private fun isAMessageWritten(screen: ScreenSeen, steps: List<ScreenStep>): Boolean =
            steps.any { ButtonMeaning.SEND in ButtonMeaning.of(it.label) } ||
                (steps.any { it.kind == ScreenStep.Kind.TYPE } && screen.fields.any { it.role == ScreenField.Role.BUTTON && ButtonMeaning.SEND in ButtonMeaning.of(it.label) })

        private fun afterTyping(screen: ScreenSeen, steps: List<ScreenStep>): List<ScreenField> =
            steps.filter { it.kind == ScreenStep.Kind.TYPE }.fold(screen) { seen, step -> boxOf(seen, step)?.let { seen.withTyped(it, step.text) } ?: seen }.fields

        private fun boxOf(screen: ScreenSeen, step: ScreenStep): Int? {
            val boxes = screen.fields.indices.filter { screen.fields[it].role == ScreenField.Role.TEXT_BOX }
            if (step.place > 0) return boxes.firstOrNull { it == step.place - 1 }
            return boxes.singleOrNull { step.label.isEmpty() || screen.fields[it].shownLabel.equals(step.label, ignoreCase = true) }
        }

        private fun nameOf(field: ScreenField): String = ScreenWatch.plain(field.label)

        private fun isPart(field: ScreenField, part: Regex): Boolean =
            field.role != ScreenField.Role.BUTTON && (part.matches(nameOf(field)) || (field.role == ScreenField.Role.TEXT && writtenOut(field, part) != null))

        private fun writtenOut(field: ScreenField, part: Regex): String? =
            PART_WITH_A_NAME.matchEntire(field.label)?.takeIf { part.matches(ScreenWatch.plain(it.groupValues[1])) }?.groupValues?.get(2)

        private fun isAnotherBox(field: ScreenField): Boolean = field.role == ScreenField.Role.TEXT_BOX && field.label.any(Char::isLetter) &&
            listOf(WHO_IT_GOES_TO, WHO_GETS_A_COPY, THE_SUBJECT).none { isPart(field, it) }

        private fun endsThePart(field: ScreenField): Boolean =
            isPart(field, WHO_IT_GOES_TO) || isPart(field, WHO_GETS_A_COPY) || ANOTHER_PART.matches(nameOf(field))

        private fun hasAnUnclearButton(top: List<ScreenField>): Boolean = top.indices.filter { isPart(top[it], WHO_IT_GOES_TO) || isPart(top[it], WHO_GETS_A_COPY) }
            .flatMap { part -> top.drop(part + 1).takeWhile { !endsThePart(it) } }
            .any { it.role == ScreenField.Role.BUTTON && !ADDRESS.containsMatchIn(it.label) && !NO_NAME.matches(nameOf(it)) }

        private fun namesAt(top: List<ScreenField>, index: Int): List<String> {
            val part = top[index]
            val own = part.typed.ifBlank { writtenOut(part, WHO_IT_GOES_TO) ?: writtenOut(part, WHO_GETS_A_COPY) ?: "" }
            val after = top.drop(index + 1).takeWhile { !endsThePart(it) }
            val beside = after.firstOrNull()?.takeIf { own.isEmpty() && part.role == ScreenField.Role.TEXT }?.let {
                if (it.role == ScreenField.Role.TEXT_BOX) it.typed else if (it.role == ScreenField.Role.TEXT) it.label else ""
            }.orEmpty()
            val chips = after.filter { it.role == ScreenField.Role.BUTTON && ADDRESS.containsMatchIn(it.label) }.map { it.label }
            return ((own + "\n" + beside).split(BETWEEN_NAMES) + chips).map(ScreenList::wholly).filter { it.isNotEmpty() }
        }
    }
}
