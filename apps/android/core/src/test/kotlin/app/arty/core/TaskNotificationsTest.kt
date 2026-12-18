package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class TaskNotificationsTest {
    private fun notice(kind: String, taskId: Long?) = Announcement(1, kind, "Allow card answered", "Allowed by Telegram: restart", taskId, emptyList())

    @Test
    fun `an answered card and the question it closes share one notification slot per task`() {
        assertEquals(TaskNotifications.tag(7), TaskNotifications.tag(7))
        assertTrue(TaskNotifications.tag(7) != TaskNotifications.tag(8))
    }

    @Test
    fun `only an answered card for a task closes an earlier Allow card`() {
        assertTrue(TaskNotifications.closesAnAllowCard(notice("answered", 7)))
        assertFalse(TaskNotifications.closesAnAllowCard(notice("answered", null)))
        assertFalse(TaskNotifications.closesAnAllowCard(notice("approval", 7)))
    }
}
