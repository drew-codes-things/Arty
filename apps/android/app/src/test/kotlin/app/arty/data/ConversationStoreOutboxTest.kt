package app.arty.data

import app.arty.core.Delivery
import java.io.File
import kotlin.io.path.createTempDirectory
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class ConversationStoreOutboxTest {
    private val root: File = createTempDirectory("outbox").toFile()

    @AfterTest
    fun clean() {
        root.deleteRecursively()
    }

    @Test
    fun `a waiting message and a snooze survive the app closing`() {
        val waiting = StoredMessage("user", "are you there?", 10L, turnId = "turn-1", delivery = Delivery.WAITING, attempts = 2, retryAt = 9_000L)
        ConversationStore(root).save(Conversation(id = "c1", messages = listOf(waiting), snoozedUntil = 123_456L))
        val back = ConversationStore(root).load("c1")!!
        assertEquals(waiting, back.messages.single())
        assertEquals(123_456L, back.snoozedUntil)
    }

    @Test
    fun `a message that may not have sent keeps its turn id for the retry`() {
        ConversationStore(root).save(Conversation(id = "c2", messages = listOf(StoredMessage("user", "hi", 1L, turnId = "turn-2", delivery = Delivery.UNSURE))))
        val message = ConversationStore(root).load("c2")!!.messages.single()
        assertEquals(Delivery.UNSURE, message.delivery)
        assertEquals("turn-2", message.turnId)
    }

    @Test
    fun `chats saved before the outbox existed open as ordinary delivered messages`() {
        val folder = File(root, "conversations").apply { mkdirs() }
        File(folder, "old.json").writeText(
            """{"id":"old","title":"t","model":"Arty","updated":1,"pendingJobId":null,"messages":[{"role":"user","content":"hi","time":5,"tools":[],"failed":false,"attachments":[]}]}""",
        )
        val back = ConversationStore(root).load("old")!!
        val message = back.messages.single()
        assertNull(message.delivery)
        assertNull(message.turnId)
        assertNull(back.snoozedUntil)
        assertEquals(0, message.attempts)
    }

    @Test
    fun `an unknown delivery word in a saved chat is read as delivered, not a crash`() {
        val folder = File(root, "conversations").apply { mkdirs() }
        File(folder, "odd.json").writeText(
            """{"id":"odd","title":"t","model":"Arty","updated":1,"messages":[{"role":"user","content":"hi","time":5,"delivery":"someday"}]}""",
        )
        assertNull(ConversationStore(root).load("odd")!!.messages.single().delivery)
    }

    @Test
    fun `a waiting message saved before the stricter rules may have been sent, so it comes back as one that may not have sent`() {
        val folder = File(root, "conversations").apply { mkdirs() }
        File(folder, "legacy.json").writeText(
            """{"id":"legacy","title":"t","model":"Arty","updated":1,"messages":[{"role":"user","content":"hi","time":5,"delivery":"WAITING","attempts":1,"retryAt":9,"turnId":"t"}]}""",
        )
        assertEquals(Delivery.UNSURE, ConversationStore(root).load("legacy")!!.messages.single().delivery)
    }

    @Test
    fun `dropping held messages leaves the delivered ones and the other chats alone`() {
        val store = ConversationStore(root)
        store.save(Conversation(id = "a", messages = listOf(
            StoredMessage("user", "old", 1L), StoredMessage("assistant", "ok", 2L), StoredMessage("user", "held", 3L, delivery = Delivery.WAITING),
        ), pendingJobId = "job"))
        store.save(Conversation(id = "b", messages = listOf(StoredMessage("user", "fine", 1L))))
        assertEquals(1, store.dropHeldMessages())
        assertEquals(listOf("old", "ok"), store.load("a")!!.messages.map { it.content })
        assertNull(store.load("a")!!.pendingJobId)
        assertEquals(1, store.load("b")!!.messages.size)
        assertEquals(0, store.dropHeldMessages())
    }
}
