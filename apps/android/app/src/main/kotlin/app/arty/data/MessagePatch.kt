package app.arty.data

interface ConversationStorage {
    fun load(id: String): Conversation?
    fun save(conversation: Conversation)
    fun list(): List<Conversation>
}

data class MessageIdentity(val role: String, val time: Long, val content: String)

fun StoredMessage.identity() = MessageIdentity(role, time, content)

data class PatchOutcome(val conversation: Conversation, val isCurrent: Boolean, val conversations: List<Conversation>)

object MessagePatch {
    fun apply(
        storage: ConversationStorage,
        current: Conversation,
        conversationId: String,
        target: MessageIdentity,
        change: (StoredMessage) -> StoredMessage,
    ): PatchOutcome? {
        val isCurrent = current.id == conversationId
        val conversation = (if (isCurrent) current else storage.load(conversationId)) ?: return null
        val index = conversation.messages.indexOfFirst { it.identity() == target }
        if (index < 0) return null
        val patched = conversation.copy(messages = conversation.messages.toMutableList().also { it[index] = change(it[index]) })
        if (isCurrent) return PatchOutcome(patched, true, emptyList())
        storage.save(patched)
        return PatchOutcome(patched, false, storage.list())
    }

    fun fresh(storage: ConversationStorage, shown: Conversation): Conversation = storage.load(shown.id) ?: shown
}
