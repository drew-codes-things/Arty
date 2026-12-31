package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ReplyCopyTest {
    private fun source(name: String) = File("src/main/kotlin/app/arty/ui/$name").readText()
    private fun functionIn(source: String, name: String) = source.substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `copying a reply has the sign of two sheets, not the sign for sharing`() {
        val chat = source("ChatScreen.kt")
        assertFalse("Icons.Filled.Share" in chat)
        val button = functionIn(chat, "CopyReplyButton")
        assertTrue("ArtyIcons.Copy" in button)
        assertTrue("\"Copy reply\"" in button)
        assertTrue("val Copy = lineIcon(\"copy\")" in source("ArtyIcons.kt"))
    }

    @Test
    fun `a tick shows for two seconds that the reply was copied, with no message of the app's own`() {
        val chat = source("ChatScreen.kt")
        val button = functionIn(chat, "CopyReplyButton")
        assertTrue("COPIED_SHOWN_MS = 2_000L" in chat)
        assertTrue("delay(COPIED_SHOWN_MS)" in button)
        assertTrue("Icons.Filled.Check" in button)
        assertFalse("notice" in button || "Toast" in button)
    }
}
