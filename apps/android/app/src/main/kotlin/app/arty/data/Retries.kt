package app.arty.data

object Retries {
    fun afterFailedReply(messages: List<StoredMessage>, newTurnId: String): List<StoredMessage> {
        val kept = messages.filterNot { it.failed }
        return kept.mapIndexed { index, message ->
            if (index == kept.lastIndex && message.role == "user") message.copy(turnId = newTurnId) else message
        }
    }
}
