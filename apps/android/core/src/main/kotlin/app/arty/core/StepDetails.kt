package app.arty.core

import org.json.JSONObject

data class TurnAddress(val chatId: String, val turnId: String) {
    companion object {
        fun of(conversationId: String, turnId: String?): TurnAddress? {
            val chat = ChatIds.plain(conversationId)
            return if (chat == null || turnId.isNullOrBlank()) null else TurnAddress(chat, turnId)
        }
    }
}

data class StepCall(val sentence: String, val state: StepState, val asked: StepText?, val cameBack: StepText?) {
    val nothingBackLine: String get() = if (state == StepState.RUNNING) "Still running" else "Nothing came back"
}

sealed interface StepOpened {
    data object Loading : StepOpened
    data object NotKept : StepOpened
    data object NotLoaded : StepOpened
    data class Shown(val calls: List<StepCall>) : StepOpened
}

object StepDetails {
    private const val COMMAND_KIND = "code"
    private const val MOST_CALLS = 60

    fun read(json: JSONObject): StepOpened {
        val asked = if (json.opt("kind") == COMMAND_KIND) TextLook.COMMAND else TextLook.PLAIN
        val listed = json.optJSONArray("calls")
        val calls = (0 until minOf(listed?.length() ?: 0, MOST_CALLS)).mapNotNull { listed?.optJSONObject(it) }.map { call ->
            StepCall(ReplySteps.sentence(call.opt("sentence")), ReplySteps.stateOf(call), textIn(call, "input") { PlainOutput.asked(it, asked) }, textIn(call, "output", PlainOutput::cameBack))
        }
        return if (calls.isEmpty()) StepOpened.NotKept else StepOpened.Shown(calls)
    }

    fun readSentences(json: JSONObject): Map<Long, String> {
        val listed = json.optJSONArray("steps") ?: return emptyMap()
        return (0 until listed.length()).mapNotNull { listed.optJSONObject(it) }.mapNotNull { step ->
            val sentence = ReplySteps.sentence(step.opt("sentence"))
            (step.opt("id") as? Number)?.toLong()?.takeIf { sentence.isNotEmpty() }?.let { it to sentence }
        }.toMap()
    }

    private fun textIn(call: JSONObject, name: String, shown: (String) -> StepText): StepText? {
        val part = call.optJSONObject(name) ?: return null
        val text = part.opt("text") as? String ?: return null
        val read = shown(text).alsoCut(part.optBoolean("cut"), part.optInt("lines_left_out").coerceAtLeast(0))
        return if (part.optBoolean("cleaned")) read.copy(hiddenNote = PlainOutput.CLEANED_NOTE) else read
    }
}
