package app.arty.core

object QuestionText {
    const val PREVIEW_CHARS = 280
    const val NOTIFICATION_LINES = 6
    const val CUT_MARK = "… [cut here]\nOpen Arty to read all of it and answer."
    private const val APPROVE = "approve"

    fun canBeShortened(message: String, isQuestion: Boolean): Boolean = !isQuestion && message.length > PREVIEW_CHARS

    fun onCard(message: String, isExpanded: Boolean, isQuestion: Boolean): String =
        if (isExpanded || !canBeShortened(message, isQuestion)) message else message.take(PREVIEW_CHARS) + "…"

    fun notificationActions(item: Announcement): List<String> =
        if (fitsNotification(item.message)) item.actions else item.actions - APPROVE

    fun inNotification(item: Announcement): String =
        if (APPROVE !in item.actions || fitsNotification(item.message)) item.message
        else item.message.lines().take(NOTIFICATION_LINES).joinToString("\n").take(PREVIEW_CHARS) + CUT_MARK

    private fun fitsNotification(message: String): Boolean =
        message.length <= PREVIEW_CHARS && message.lines().size <= NOTIFICATION_LINES
}
