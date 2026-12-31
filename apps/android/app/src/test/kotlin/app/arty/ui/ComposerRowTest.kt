package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ComposerRowTest {
    private val chat = File("src/main/kotlin/app/arty/ui/ChatScreen.kt").readText()
    private fun functionIn(source: String, name: String) = source.substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `nothing is left below the message box`() {
        assertFalse("StatusBar(" in chat)
        assertTrue(Regex("InputBar\\(vm\\)\\s*}\\s*}").containsMatchIn(functionIn(chat, "ChatLayout")))
    }

    @Test
    fun `the chat's numbers sit with the thinking options`() {
        assertTrue("TurnStatus.chatStats(" in functionIn(chat, "InputBar"))
        assertTrue("ComposerTopRow(stats" in functionIn(chat, "ReplyModeSwitch"))
    }

    @Test
    fun `the room for the numbers comes from the widest ones, so the box stays still when they change`() {
        val row = File("src/main/kotlin/app/arty/ui/ComposerTopRow.kt").takeIf { it.exists() }?.readText().orEmpty()
        assertTrue("ComposerNumbers.parts(ComposerNumbers.WIDEST)" in row)
        assertTrue("ComposerNumbers.place(widest" in row)
    }
}
