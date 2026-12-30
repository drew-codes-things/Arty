package app.arty.core

data class HomeDevice(val id: String, val name: String, val room: String, val kind: String, val may: String, val change: String) {
    val facts: String get() = listOf(room, kind, id).filter(String::isNotEmpty).joinToString(", ")
    private val searched: String get() = "$name $facts".lowercase()

    fun matches(words: List<String>): Boolean = searched.let { text -> words.all { it in text } }
}

data class HomeListing(
    val answers: Boolean = true, val whyNoList: String = "", val notes: List<String> = emptyList(), val devices: List<HomeDevice> = emptyList(),
) {
    val hasSearch: Boolean get() = devices.size > SEARCH_FROM

    fun found(typed: String): List<HomeDevice> = wordsIn(typed).let { words -> devices.filter { it.matches(words) } }

    fun countWords(typed: String, seen: Int): String = when {
        seen == 0 -> NO_MATCH
        wordsIn(typed).isEmpty() -> "${devices.size} devices"
        else -> "$seen of ${devices.size} devices"
    }

    private fun wordsIn(typed: String) = typed.lowercase().split(SPACES).filter(String::isNotEmpty)

    companion object {
        const val NO_DEVICES = "Home Assistant has no devices Arty could show."
        const val SEARCH = "Search by name, room or kind"
        private const val NO_MATCH = "No device matches."
        private const val SEARCH_FROM = 20
        private val SPACES = Regex("\\s+")

        internal fun fromPlain(plain: Map<String, Any?>) = HomeListing(
            plain["home_answers"] != false, plain.text("why_no_list"), plain.texts("notes"),
            plain.maps("devices").map { HomeDevice(it.text("id"), it.text("name"), it.text("room"), it.text("kind"), it.text("may"), it.text("change")) },
        )
    }
}

data class DevicesDraft(val ticks: Map<String, String>) : FieldDraft {
    fun isUsed(id: String): Boolean = id in ticks

    fun mayChange(id: String): Boolean = ticks[id] == MAY_CHANGE

    fun withUse(id: String, isOn: Boolean) = DevicesDraft(if (isOn) ticks + (id to MAY_USE) else ticks - id)

    fun withChange(id: String, isOn: Boolean) = if (isUsed(id)) DevicesDraft(ticks + (id to if (isOn) MAY_CHANGE else MAY_USE)) else this

    private companion object {
        const val MAY_USE = "allowed"
        const val MAY_CHANGE = "may change"
    }
}
