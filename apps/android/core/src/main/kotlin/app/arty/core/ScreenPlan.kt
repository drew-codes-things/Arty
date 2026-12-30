package app.arty.core

import org.json.JSONArray
import org.json.JSONObject

data class ScreenStep(val kind: Kind, val label: String = "", val place: Int = 0, val text: String = "") {
    enum class Kind(val wire: String) { TAP("tap"), TYPE("type"), SCROLL_DOWN("scroll_down"), SCROLL_UP("scroll_up"), BACK("back") }

    val isAScroll: Boolean get() = kind == Kind.SCROLL_DOWN || kind == Kind.SCROLL_UP

    fun inWords(): String = when (kind) {
        Kind.TAP -> "Tap \"$label\"" + (if (place > 0) " (number $place on the screen)" else "") + warning()
        Kind.TYPE -> "Type into ${if (label.isEmpty()) "the only text box" else "\"$label\""}, replacing what is there: $text"
        Kind.SCROLL_DOWN -> "Scroll down"
        Kind.SCROLL_UP -> "Scroll up"
        Kind.BACK -> "Go back"
    }

    private fun warning(): String {
        val meanings = ButtonMeaning.of(label)
        return if (meanings.isEmpty()) "" else ". CAREFUL: this button may ${meanings.joinToString(" or ") { it.words }}"
    }
}

data class ScreenPlan(val app: String, val steps: List<ScreenStep>, val reading: Long = 0) {
    fun card(appOnThisPhone: String? = null, whatIsOpen: String = "", screen: ScreenSeen? = null): AllowCard = AllowCard(
        if (steps.isEmpty()) "Let Arty read this app's screen?" else "Let Arty work this app?",
        listOf("App: ${appOnThisPhone ?: app}") + whereItActs(whatIsOpen, appOnThisPhone ?: app, screen) + steps.mapIndexed { index, step -> "${index + 1}. ${step.inWords()}" } +
            "At the end Arty reads the words on that app's screen.",
        "Allow",
    )

    private fun whereItActs(whatIsOpen: String, app: String, screen: ScreenSeen?): List<String> {
        val isSent = steps.any { ButtonMeaning.SEND in ButtonMeaning.of(it.label) }
        val place = "On this screen only: $whatIsOpen in $app"
        val addressees = screen?.let { ScreenAddressees.of(it, steps, whatIsOpen) }
        return when {
            whatIsOpen.isEmpty() -> emptyList()
            addressees != null -> listOf(addressees.inWords(app, isSent), place)
            else -> listOf(if (isSent) "Send to $whatIsOpen in $app" else place)
        }
    }

    fun toJson(): JSONObject = JSONObject().put("app", app).put("reading", reading).put("steps", JSONArray().also { list ->
        steps.forEach { list.put(JSONObject().put("do", it.kind.wire).put("label", it.label).put("place", it.place).put("text", it.text)) }
    })

    companion object {
        const val MAX_STEPS = 12
        const val MAX_LABEL_CHARS = 80
        const val MAX_TEXT_CHARS = 500
        private const val MAX_APP_CHARS = 40

        fun read(data: JSONObject): ScreenPlan? {
            val app = plain(data.opt("app"), MAX_APP_CHARS)?.takeIf { it.isNotEmpty() } ?: return null
            val listed = data.opt("steps") as? JSONArray ?: return null
            if (listed.length() > MAX_STEPS) return null
            val steps = (0 until listed.length()).map { step(listed.opt(it) as? JSONObject ?: return null) ?: return null }
            return ScreenPlan(app, steps, readingNumber(data) ?: return null)
        }

        private fun readingNumber(data: JSONObject): Long? = when (val number = data.opt("reading") ?: 0) {
            is Int, is Long -> (number as Number).toLong().takeIf { it >= 0 }
            else -> null
        }

        private fun step(data: JSONObject): ScreenStep? {
            val kind = ScreenStep.Kind.entries.firstOrNull { it.wire == data.opt("do") } ?: return null
            val label = plain(data.opt("label") ?: "", MAX_LABEL_CHARS) ?: return null
            val text = plain(data.opt("text") ?: "", MAX_TEXT_CHARS) ?: return null
            val place = (data.opt("place") ?: 0) as? Int ?: return null
            val isComplete = when (kind) {
                ScreenStep.Kind.TAP -> label.isNotEmpty() && text.isEmpty()
                ScreenStep.Kind.TYPE -> text.isNotEmpty()
                else -> label.isEmpty() && text.isEmpty() && place == 0
            }
            return if (isComplete && place in 0..ScreenList.MAX_FIELDS) ScreenStep(kind, label, place, text) else null
        }

        private fun plain(value: Any?, limit: Int): String? =
            (value as? String)?.takeIf { it.length <= limit && it.trim() == it && !HIDDEN_CHARACTER.containsMatchIn(it) }

        private val HIDDEN_CHARACTER = Regex("""[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]""")
    }
}

private const val LETTER = """[\p{L}\p{N}_]"""

enum class ButtonMeaning(val words: String, private val said: String) {
    BUY("buy something", """buy\w*|purchas\w*|orders?|check ?out|subscrib\w*|book|bid|rent|upgrade|kauf\w*|bestell\w*|achet\w*|comprar?"""),
    PAY("pay", """\w*pay|payments?|donat\w*|transfer|bezahl\w*|überweis\w*|zahlen|payer|pagar?"""),
    SEND("send something", """send\w*|sent|submit|reply|forward|share|invite|absenden|teilen|antworten|envoyer|enviar|invia\w*|wyślij|verstu\w*|verzend\w*|skicka"""),
    CALL("call someone", """call|dial|anrufen|appeler|llamar"""),
    DELETE("delete something", """delet\w*|remov\w*|eras\w*|clear|discard|uninstall|unsubscribe|unfollow|block|reset|\w*lösch\w*|entfern\w*|supprimer|elimina\w*|borrar|verwijder\w*|cancella\w*|apagar|excluir|usuń|radera|slett?\w*"""),
    ARCHIVE("archive something", """archiv\w*|arkiv\w*|arquiv\w*|zarchiwiz\w*"""),
    POST("post something", """post|publish|tweet|comment|upload|veröffentlich\w*|publier|publicar"""),
    CONFIRM("confirm something",
        """confirm\w*|accept\w*|agree|allow|approv\w*|ok|okay|yes|continue|proceed|next|done|apply|save|sign|bestätig\w*|akzept\w*|ja|weiter|fertig|oui|sí|valider|aceptar|continuar"""),
    ;

    private val pattern = Regex("(?<!$LETTER)(?:${said.replace("\\w", LETTER)})(?!$LETTER)", RegexOption.IGNORE_CASE)

    companion object {
        fun of(label: String): Set<ButtonMeaning> = entries.filter { it.pattern.containsMatchIn(label) }.toSet()
    }
}
