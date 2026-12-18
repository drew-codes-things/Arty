package app.arty.core

data class ShareLink(val id: String, val title: String, val expires: Double, val url: String, val reach: String)

data class ShareLength(val label: String, val hours: Int)

object ShareView {
    const val LATER = "later"
    const val TASK = "task"
    private const val FINISHED = "done"
    private const val HOME_WORDS = "Only opens on your home network"
    private val REACH_WORDS = mapOf("anywhere" to "Works anywhere", "home" to HOME_WORDS)
    private val FAILURE_WORDS = mapOf(
        409 to "Only a finished answer can be shared.",
        429 to "Too many share links are live. Revoke some first.",
        413 to "That answer is too long to share.",
        404 to "That answer is gone.",
    )
    val LENGTHS = listOf(ShareLength("1 week", 168), ShareLength("1 day", 24), ShareLength("30 days", 720))
    const val ONLY_THIS = "Only this answer is shared: no chat, memory or files."
    const val SHOWN_ONCE = "Copy it now: Arty keeps only a fingerprint of the link, so it can't show it again."

    fun canShare(item: LaterItem): Boolean = item.status == FINISHED && !item.answer.isNullOrEmpty()

    fun canShare(task: ArtyTask): Boolean = task.status == FINISHED && !task.result.isNullOrEmpty()

    fun key(kind: String, sourceId: String): String = "$kind:$sourceId"

    fun reachWords(reach: String): String = REACH_WORDS[reach] ?: HOME_WORDS

    fun failureWords(status: Int): String? = FAILURE_WORDS[status]
}
