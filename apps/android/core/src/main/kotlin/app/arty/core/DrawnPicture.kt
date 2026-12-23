package app.arty.core

import org.json.JSONObject

data class DrawnPicture(
    val id: String,
    val state: String,
    val note: String = "",
    val description: String = "",
    val madeBy: String = "",
) {
    val beingMade: Boolean get() = state in PROGRESS_LINES
    val done: Boolean get() = state == DONE
    val line: String get() = PROGRESS_LINES[state] ?: note.ifBlank { GONE }
    val fileName: String
        get() = description.lowercase().replace(NOT_PLAIN, "-").trim('-').take(FILE_NAME_LENGTH).trimEnd('-').ifEmpty { "picture" } + ".png"

    companion object {
        const val GONE = "This picture is no longer there."
        const val STATUS_UNKNOWN = "Arty can't say right now whether it can make pictures."
        const val POLL_MS = 3000L
        private const val DONE = "done"
        private const val FILE_NAME_LENGTH = 40
        private val PROGRESS_LINES = mapOf("waiting" to "Waiting to draw...", "drawing" to "Drawing...")
        private val NOT_PLAIN = Regex("[^a-z0-9]+")
        private val ID = Regex("[A-Za-z0-9_-]{1,64}")

        fun waiting(id: String) = DrawnPicture(id, "waiting")

        fun gone(id: String) = DrawnPicture(id, "failed", GONE)

        fun usableId(id: String?): String? = id?.takeIf(ID::matches)

        fun fromJson(json: JSONObject) = DrawnPicture(
            json.getString("id"), json.getString("state"), json.optString("note"), json.optString("description"), json.optString("made_by"),
        )
    }
}
