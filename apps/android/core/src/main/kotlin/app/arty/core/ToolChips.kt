package app.arty.core

object ToolChips {
    const val CONFIDENCE_HELD = "confidence_held"
    const val UNKNOWABLE_HELD = "unknowable_held"
    private val HIDDEN = setOf(CONFIDENCE_HELD, UNKNOWABLE_HELD)

    fun shown(tools: List<String>): List<String> = tools.filterNot { it in HIDDEN }
}
