package app.arty.data

import app.arty.core.ReplyStep
import app.arty.core.ReplySteps
import app.arty.core.StepPage
import app.arty.core.StepState
import app.arty.core.Timeline
import java.io.File
import kotlin.io.path.createTempDirectory
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ConversationStoreStepsTest {
    private val root: File = createTempDirectory("steps").toFile()

    @AfterTest
    fun clean() {
        root.deleteRecursively()
    }

    @Test
    fun `the steps of a reply are still there when the chat is opened again`() {
        val step = ReplyStep(1, "search", "Searched the web", StepState.DONE, 1_200, "lighthouses",
            listOf(StepPage("All", "sea.example", "https://sea.example/list")), 2)
        val reply = StoredMessage("assistant", "Here.", 10L, timeline = Timeline(listOf(step), 12_000))
        ConversationStore(root).save(Conversation(id = "c1", messages = listOf(reply)))
        assertEquals(reply, ConversationStore(root).load("c1")!!.messages.single())
    }

    @Test
    fun `a chat saved before steps existed opens without them`() {
        File(root, "conversations").mkdirs()
        File(root, "conversations/c2.json").writeText("""{"id":"c2","messages":[{"role":"assistant","content":"old","time":1}]}""")
        assertNull(ConversationStore(root).load("c2")!!.messages.single().timeline)
    }

    @Test
    fun `a message the owner didn't type is still marked so when the chat is opened again`() {
        val messages = listOf(StoredMessage("user", "Open my notes", 1L), StoredMessage("user", "The steps in Notes are done.", 2L, isTyped = false))
        ConversationStore(root).save(Conversation(id = "c3", messages = messages))
        assertEquals(listOf(true, false), ConversationStore(root).load("c3")!!.messages.map { it.isTyped })
        assertTrue(ConversationStore(root).apply { File(root, "conversations/c4.json").writeText("""{"id":"c4","messages":[{"role":"user","content":"old"}]}""") }
            .load("c4")!!.messages.single().isTyped)
    }

    @Test
    fun `a reply waits for an OK by its steps, and one that failed has no question to go to`() {
        fun reply(state: StepState, failed: Boolean = false) =
            StoredMessage("assistant", "Shall I go ahead?", 1L, failed = failed, timeline = Timeline(listOf(ReplyStep(1, "mail", "Wrote an email", state)), 900))
        assertTrue(reply(StepState.WAITING).waitsForAnOk)
        assertFalse(reply(StepState.DONE).waitsForAnOk)
        assertFalse(reply(StepState.WAITING, failed = true).waitsForAnOk)
        assertFalse(StoredMessage("user", "yes", 2L).waitsForAnOk)
    }

    private fun loadedSteps(id: String, steps: String): Timeline {
        File(root, "conversations").mkdirs()
        File(root, "conversations/$id.json").writeText(
            """{"id":"$id","messages":[{"role":"assistant","content":"a","time":1,"timeline":{"ms":1,"steps":[$steps]}}]}""")
        return ConversationStore(root).load(id)!!.messages.single().timeline!!
    }

    @Test
    fun `a stored reply cannot hold a step that is still live`() {
        assertEquals(StepState.DONE, loadedSteps("c3", """{"id":1,"label":"One","state":"live"}""").steps.single().state)
    }

    @Test
    fun `stored steps over the size limit are cut down when they are loaded`() {
        val address = "https://sea.example/" + "a".repeat(400)
        val pages = (1..8).joinToString(",") { """{"title":"Page $it","site":"sea.example","url":"$address$it"}""" }
        val loaded = loadedSteps("c4", (1..5).joinToString(",") { """{"id":$it,"label":"One","pages":[$pages]}""" })
        assertEquals(5, loaded.steps.size)
        assertTrue(ReplySteps.toJson(loaded).toString().length <= 12_000)
    }
}
