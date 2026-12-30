package app.arty.core

import kotlin.math.ceil

data class UndoEntry(
    val id: String,
    val kind: String,
    val what: String,
    val state: String,
    val canUndo: Boolean,
    val created: Double,
    val secondsLeft: Double?,
)

data class UndoList(val items: List<UndoEntry>, val windowMinutes: Int)

object UndoPage {
    const val TITLE = "Undo"
    const val HELP = "What Arty added for you in the last two hours, and messages or deletes it is still holding. One tap takes one back."
    const val EMPTY = "Nothing to undo. What Arty adds for you shows up here for two hours."
    const val ASK_IN_CHAT = "For Starfire Calendar and Drive, say \"undo that\" in the chat. Sent email can't be taken back."
    const val NOT_THERE_YET = "This Arty can't list what can be undone yet. Update Arty's server first."
    const val QUESTION = "Undo this?"
    const val COUNTING_REFRESH_MS = 2_000L
    private const val NOT_FOUND = 404
    private const val SECONDS_PER_MINUTE = 60

    fun state(entry: UndoEntry): String {
        val left = ceil(entry.secondsLeft ?: return entry.state).toInt()
        return "${entry.state}, goes ahead in $left ${if (left == 1) "second" else "seconds"}"
    }

    fun until(entry: UndoEntry, windowMinutes: Int): Double? =
        if (entry.canUndo && entry.secondsLeft == null && windowMinutes > 0) entry.created + windowMinutes * SECONDS_PER_MINUTE else null

    fun isCounting(items: List<UndoEntry>): Boolean = items.any { it.secondsLeft != null }

    fun problem(error: ArtyException): String = if (error.status == NOT_FOUND) NOT_THERE_YET else error.message ?: Problem.GENERIC
}
