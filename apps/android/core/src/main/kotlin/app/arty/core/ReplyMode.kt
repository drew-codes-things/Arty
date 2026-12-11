package app.arty.core

enum class ReplyMode(val label: String, val thinks: Boolean, val description: String) {
    INSTANT("Instant", false, "Instant: quick replies"),
    THINKING("Thinking", true, "Thinking: works it through step by step, a little slower");

    val stored: String get() = name

    companion object {
        val DEFAULT = INSTANT

        fun stored(value: String?): ReplyMode = entries.firstOrNull { it.stored == value } ?: DEFAULT

        fun forTurn(chosen: ReplyMode, inCall: Boolean): ReplyMode = if (inCall) INSTANT else chosen
    }
}
