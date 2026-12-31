package app.arty

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import app.arty.core.Ratings
import app.arty.data.MessageIdentity

data class RatingReason(val conversationId: String, val target: MessageIdentity, val reply: String, val question: String?, val rating: String)

class OpenReason {
    private var asked by mutableStateOf<RatingReason?>(null)
    var typed by mutableStateOf(""); private set

    fun ask(reason: RatingReason) {
        asked = reason
        typed = ""
    }

    fun type(text: String) {
        typed = text.take(Ratings.MAX_REASON_CHARS)
    }

    fun under(conversationId: String, reply: MessageIdentity?): RatingReason? =
        asked?.takeIf { it.conversationId == conversationId && it.target == reply }

    fun isAbout(target: MessageIdentity): Boolean = asked?.target == target

    fun close() {
        asked = null
        typed = ""
    }

    fun closeAfter(answered: RatingReason) {
        if (asked == answered) close()
    }
}
