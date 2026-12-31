package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class QuestionTextTest {
    private val long = "x".repeat(QuestionText.PREVIEW_CHARS) + "Read what I remember about you."

    private fun notice(message: String, actions: List<String> = listOf("approve", "deny")) =
        Announcement(1, "approval", "Plugin: dice", message, 7, actions)

    @Test
    fun `a question is always shown whole and an update can be shortened`() {
        assertEquals(long, QuestionText.onCard(long, isExpanded = false, isQuestion = true))
        assertEquals(long, QuestionText.onCard(long, isExpanded = true, isQuestion = false))
        assertEquals("x".repeat(QuestionText.PREVIEW_CHARS) + "…", QuestionText.onCard(long, isExpanded = false, isQuestion = false))
        assertFalse(QuestionText.canBeShortened(long, isQuestion = true))
        assertTrue(QuestionText.canBeShortened(long, isQuestion = false))
    }

    @Test
    fun `a notification that cannot show all of a question says so and offers no approve`() {
        val manyLines = List(QuestionText.NOTIFICATION_LINES + 1) { "line" }.joinToString("\n")
        for (message in listOf(long, manyLines)) {
            assertEquals(listOf("deny"), QuestionText.notificationActions(notice(message)))
            assertTrue(QuestionText.inNotification(notice(message)).endsWith(QuestionText.CUT_MARK))
        }
        assertFalse("remember about you" in QuestionText.inNotification(notice(long)))
    }

    @Test
    fun `a short question keeps its buttons and any other notification its text`() {
        assertEquals(listOf("approve", "deny"), QuestionText.notificationActions(notice("Restart Plex?")))
        assertEquals("Restart Plex?", QuestionText.inNotification(notice("Restart Plex?")))
        assertEquals(long, QuestionText.inNotification(notice(long, emptyList())))
        assertEquals(listOf("done", "cancel"), QuestionText.notificationActions(notice(long, listOf("done", "cancel"))))
    }

    @Test
    fun `a question shows its hidden signs on the card and in the notification`() {
        HiddenCases.all.forEach { case ->
            val item = notice("a${case.text}b").copy(title = "t${case.text}")
            assertEquals("a${case.marked}b", QuestionText.onCard(item.message, isExpanded = false, isQuestion = true), case.name)
            assertEquals("t${case.marked}", QuestionText.title(item), case.name)
            assertEquals("t${case.marked}: a${case.marked}b", QuestionText.onOneLine(item), case.name)
            assertEquals(if (case.isHidden) "${HiddenText.NOTE}\na${case.marked}b" else "a${case.marked}b", QuestionText.inNotification(item), case.name)
        }
    }

    @Test
    fun `marks count when a question has to fit in a notification`() {
        val item = notice("\u202E".repeat(QuestionText.PREVIEW_CHARS / 2))
        assertEquals(listOf("deny"), QuestionText.notificationActions(item))
        assertTrue(QuestionText.inNotification(item).startsWith(HiddenText.NOTE) && QuestionText.inNotification(item).endsWith(QuestionText.CUT_MARK))
    }
}
