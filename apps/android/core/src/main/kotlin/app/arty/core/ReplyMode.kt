package app.arty.core

enum class ReplyMode(val label: String, val thinks: Boolean, val description: String) {
    INSTANT("Instant", false, "Instant: quick replies"),
    THINKING("Thinking", true, "Thinking: works it through step by step, a little slower");

    val stored: String get() = name

    companion object {
        val DEFAULT = INSTANT

        fun stored(value: String?): ReplyMode = entries.firstOrNull { it.stored == value } ?: DEFAULT

        const val CANT_THINK_NOTE = "This model can't think; replies are Instant."
        const val THINKING_NOT_USED_NOTE = "Thinking wasn't used for this reply."

        fun thinkingAvailable(models: List<ModelOption>, modelId: String): Boolean =
            models.firstOrNull { it.id == modelId }?.canThink != false

        fun shown(chosen: ReplyMode, available: Boolean): ReplyMode = if (available) chosen else INSTANT

        fun forTurn(chosen: ReplyMode, inCall: Boolean): ReplyMode = if (inCall) INSTANT else chosen
    }
}
