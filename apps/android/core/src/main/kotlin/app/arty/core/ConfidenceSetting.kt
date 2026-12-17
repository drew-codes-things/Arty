package app.arty.core

object ConfidenceSetting {
    const val LOWEST_PERCENT = 50
    const val HIGHEST_PERCENT = 95
    const val PERCENT_STEP = 5
    const val DEFAULT_PERCENT = 80
    const val TITLE = "Only answer when sure"

    val PERCENT_CHOICES: List<Int> = (LOWEST_PERCENT..HIGHEST_PERCENT step PERCENT_STEP).toList()

    fun storedPercent(value: Int): Int = if (value in PERCENT_CHOICES) value else DEFAULT_PERCENT

    fun forTurn(on: Boolean, percent: Int): Int? = if (on) storedPercent(percent) else null

    fun nextPercent(percent: Int): Int {
        val at = PERCENT_CHOICES.indexOf(storedPercent(percent))
        return PERCENT_CHOICES[(at + 1) % PERCENT_CHOICES.size]
    }

    fun percentLabel(percent: Int): String = "At least ${storedPercent(percent)}% sure"
}
