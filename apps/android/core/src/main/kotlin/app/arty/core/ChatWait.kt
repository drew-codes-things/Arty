package app.arty.core

class AnswerWait(private val startedMs: Long, private val giveUpMs: Long) {
    private var awayMs = 0L

    fun wasAway(milliseconds: Long) {
        awayMs += milliseconds
    }

    fun isOver(nowMs: Long): Boolean {
        val waitedMs = nowMs - startedMs
        return waitedMs - awayMs >= giveUpMs || waitedMs >= ANSWER_KEPT_MS
    }

    private companion object {
        const val ANSWER_KEPT_MS = 60 * 60 * 1000L
    }
}

object ChatWait {
    const val RESTARTED = "Arty restarted before answering. Tap retry to ask again."
    const val EXPIRED = "That answer took too long and Arty cleared it. Tap retry to ask again."
    const val GAVE_UP = "No answer after 20 minutes. Tap retry to ask again."
    private const val NOT_FOUND = 404
    private const val GONE = 410
    private val passingOutages = setOf(0, 429, 500, 502, 503, 504)
    private val cloudflareOriginFaults = 520..530
    private val redirects = 300..399

    fun awayReason(error: ArtyException): String? =
        error.message.takeIf { error.accessLapsed || error.status == ArtyClient.IDENTITY_NOT_PROVEN || error.status in redirects }

    fun failure(error: ArtyException): String? = when (error.status) {
        in passingOutages, in cloudflareOriginFaults -> null
        NOT_FOUND -> RESTARTED
        GONE -> EXPIRED
        else -> error.message ?: "Request failed (HTTP ${error.status})."
    }
}
