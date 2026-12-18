package app.arty.core

object TaskNotifications {
    const val ANSWERED_KIND = "answered"
    const val NOTIFICATION_ID = 1
    const val ANSWERED_VIA = "android"
    private const val TAG_PREFIX = "task-"

    fun tag(taskId: Long): String = "$TAG_PREFIX$taskId"

    fun closesAnAllowCard(item: Announcement): Boolean = item.kind == ANSWERED_KIND && item.taskId != null
}
