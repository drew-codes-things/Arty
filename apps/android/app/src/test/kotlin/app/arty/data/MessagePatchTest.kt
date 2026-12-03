package app.arty.data

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class MessagePatchTest {
    private class MemoryStorage(initial: List<Conversation>) : ConversationStorage {
        val saved = initial.associateBy { it.id }.toMutableMap()
        override fun load(id: String) = saved[id]
        override fun save(conversation: Conversation) {
            saved[conversation.id] = conversation
        }
        override fun list() = saved.values.sortedBy { it.id }
    }

    private fun message(role: String, text: String, time: Long, failed: Boolean = false) = StoredMessage(role, text, time, failed = failed)

    private val chatA = Conversation(
        id = "a",
        messages = listOf(message("user", "hi", 1), message("assistant", "boom", 2, failed = true), message("user", "hi", 3), message("assistant", "hello", 4)),
    )
    private val chatB = Conversation(id = "b", messages = listOf(message("user", "other", 10)))

    private fun rated(m: StoredMessage) = m.copy(rating = "up", ratingId = 7)

    @Test
    fun `a rating saved after switching chats lands in the chat it was made in`() {
        val storage = MemoryStorage(listOf(chatA, chatB))
        val target = chatA.messages[3].identity()
        val outcome = MessagePatch.apply(storage, chatB, "a", target, ::rated)!!
        assertEquals(false, outcome.isCurrent)
        assertEquals("up", storage.load("a")!!.messages[3].rating)
        assertEquals("up", outcome.conversations.first { it.id == "a" }.messages[3].rating)
        assertEquals("up", MessagePatch.fresh(storage, chatA).messages[3].rating)
        assertEquals(7L, MessagePatch.fresh(storage, chatA).messages[3].ratingId)
    }

    @Test
    fun `a stale copy from the drawer is replaced by the stored one`() {
        val storage = MemoryStorage(listOf(chatA, chatB))
        MessagePatch.apply(storage, chatB, "a", chatA.messages[3].identity(), ::rated)
        assertEquals(null, chatA.messages[3].rating)
        assertEquals("up", MessagePatch.fresh(storage, chatA).messages[3].rating)
        assertEquals(chatB, MessagePatch.fresh(storage, chatB))
        val unsaved = Conversation(id = "new")
        assertEquals(unsaved, MessagePatch.fresh(storage, unsaved))
    }

    @Test
    fun `a rating follows its message when an earlier failed reply is removed`() {
        val storage = MemoryStorage(listOf(chatA))
        val target = chatA.messages[3].identity()
        val afterRetry = chatA.copy(messages = chatA.messages.filterNot { it.failed })
        val outcome = MessagePatch.apply(storage, afterRetry, "a", target, ::rated)!!
        assertTrue(outcome.isCurrent)
        assertEquals(listOf(null, null, "up"), outcome.conversation.messages.map { it.rating })
        assertEquals("hello", outcome.conversation.messages.last().content)
    }

    @Test
    fun `a message that is gone or a chat that is gone patches nothing`() {
        val storage = MemoryStorage(listOf(chatA))
        assertNull(MessagePatch.apply(storage, chatA, "a", MessageIdentity("assistant", 99, "nope"), ::rated))
        assertNull(MessagePatch.apply(storage, chatA, "missing", chatA.messages[0].identity(), ::rated))
    }

    @Test
    fun `the patched current chat is returned for the screen to save`() {
        val storage = MemoryStorage(listOf(chatA))
        val outcome = MessagePatch.apply(storage, chatA, "a", chatA.messages[3].identity(), ::rated)!!
        assertTrue(outcome.isCurrent)
        assertNull(storage.load("a")!!.messages[3].rating)
        assertEquals("up", outcome.conversation.messages[3].rating)
    }
}
