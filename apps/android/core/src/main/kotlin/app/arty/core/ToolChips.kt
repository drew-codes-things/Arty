package app.arty.core

object ToolChips {
    const val CONFIDENCE_HELD = "confidence_held"
    const val UNKNOWABLE_HELD = "unknowable_held"
    private const val FETCHES_TOOLS = "use_tools"
    private val HIDDEN = setOf(CONFIDENCE_HELD, UNKNOWABLE_HELD, FETCHES_TOOLS)

    fun shown(tools: List<String>): List<String> = tools.filterNot { it in HIDDEN }

    fun usedLine(tools: List<String>): String? {
        val names = shown(tools).distinct().map { it.substringAfter("__").replace('_', ' ') }
        return if (names.isEmpty()) null else "used " + names.joinToString(" · ")
    }
}
