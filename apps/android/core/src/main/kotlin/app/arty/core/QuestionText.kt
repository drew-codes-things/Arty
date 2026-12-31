package app.arty.core

object QuestionText {
    const val PREVIEW_CHARS = 280
    const val NOTIFICATION_LINES = 6
    const val CUT_MARK = "… [cut here]\nOpen Arty to read all of it and answer."
    private const val APPROVE = "approve"

    fun canBeShortened(message: String, isQuestion: Boolean): Boolean = !isQuestion && message.length > PREVIEW_CHARS

    fun onCard(message: String, isExpanded: Boolean, isQuestion: Boolean): String =
        HiddenText.marked(if (isExpanded || !canBeShortened(message, isQuestion)) message else message.take(PREVIEW_CHARS) + "…")

    fun title(item: Announcement): String = HiddenText.marked(item.title)

    fun onOneLine(item: Announcement): String = HiddenText.marked("${item.title}: ${item.message}")

    fun notificationActions(item: Announcement): List<String> =
        if (fitsNotification(shown(item))) item.actions else item.actions - APPROVE

    fun inNotification(item: Announcement): String =
        if (APPROVE !in item.actions || fitsNotification(shown(item))) shown(item)
        else shown(item).split("\n").take(NOTIFICATION_LINES).joinToString("\n").take(PREVIEW_CHARS) + CUT_MARK

    private fun shown(item: Announcement): String =
        listOfNotNull(HiddenText.noteFor(item.title, item.message), HiddenText.marked(item.message)).joinToString("\n")

    private fun fitsNotification(message: String): Boolean =
        message.length <= PREVIEW_CHARS && message.split("\n").size <= NOTIFICATION_LINES
}
