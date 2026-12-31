package app.arty.core

enum class Delivery { SENDING, WAITING, UNSURE }

data class Handover(val delivery: Delivery, val attempts: Int = 0, val retryAt: Long = 0L, val mayBeTaken: Boolean = false)

object Outbox {
    const val WAITING_LABEL = "Waiting to send"
    const val UNSURE_LABEL = "May not have sent"
    const val WAITING_BLOCK = "A message is still waiting to send. It goes first."
    const val RETRY_NOTE = "If it did arrive, Arty may answer twice."
    const val STALE_NOTE = "This was sent over an hour ago, so Arty can't tell if it already has it. It may answer twice."
    const val UNSURE_BLOCK = "A message may not have sent. Retry it or delete it first."

    private const val KEY_WINDOW_MS = 3_600_000L
    private const val NETWORK_FAILURE = 0
    private const val CLOUDFLARE_GATEWAY_TIMEOUT = 524
    const val AUTO_RETRY_LIMIT_MS = 50 * 60 * 1000L
    private val safeToRetry = setOf(429, 503, 521, 522, 523, 525, 526, 530)
    private val mayHaveBeenTaken = setOf(502, 504, 520, 527, 528, 529)
    private val backoffStepsMs = listOf(2_000L, 5_000L, 15_000L, 30_000L, 60_000L)
    private val lostAnswers = setOf(ChatWait.RESTARTED, ChatWait.EXPIRED, ChatWait.GAVE_UP)

    fun backoffMs(attempts: Int): Long = if (attempts < 1) 0L else backoffStepsMs[minOf(attempts, backoffStepsMs.size) - 1]

    fun refusalMayHaveBeenTaken(error: ArtyException): Boolean = error.status in mayHaveBeenTaken

    fun mayHaveArrived(error: ArtyException): Boolean = classifyFailure(error, Long.MAX_VALUE) == Delivery.UNSURE

    fun classifyFailure(error: ArtyException, ageMs: Long, mayGoLater: Boolean): Delivery? =
        classifyFailure(error, ageMs).let { if (it == Delivery.WAITING && !mayGoLater) Delivery.UNSURE else it }

    fun classifyFailure(error: ArtyException, ageMs: Long): Delivery? = when {
        error.status == NETWORK_FAILURE -> if (error.neverSent) Delivery.WAITING else Delivery.UNSURE
        error.status == CLOUDFLARE_GATEWAY_TIMEOUT -> Delivery.UNSURE
        error.status in safeToRetry -> Delivery.WAITING
        refusalMayHaveBeenTaken(error) -> if (ageMs < AUTO_RETRY_LIMIT_MS) Delivery.WAITING else Delivery.UNSURE
        else -> null
    }

    fun expireIfStale(handover: Handover, sentAtMs: Long, nowMs: Long): Handover =
        if (handover.delivery == Delivery.WAITING && handover.mayBeTaken && nowMs - sentAtMs >= AUTO_RETRY_LIMIT_MS) {
            Handover(Delivery.UNSURE, handover.attempts, 0L)
        } else handover

    fun staleAt(handover: Handover, sentAtMs: Long): Long? = if (handover.mayBeTaken) sentAtMs + AUTO_RETRY_LIMIT_MS else null

    fun retryWarning(sentAtMs: Long, nowMs: Long): String? = if (nowMs - sentAtMs > KEY_WINDOW_MS) STALE_NOTE else null

    fun replyNeverCame(failure: String): Boolean = failure in lostAnswers

    fun afterFailure(previous: Handover?, kind: Delivery, now: Long, mayBeTaken: Boolean = false): Handover = when (kind) {
        Delivery.WAITING -> {
            val attempts = (previous?.attempts ?: 0) + 1
            Handover(Delivery.WAITING, attempts, now + backoffMs(attempts), mayBeTaken)
        }
        else -> Handover(kind, previous?.attempts ?: 0, 0L)
    }

    fun sending(previous: Handover? = null): Handover = Handover(Delivery.SENDING, previous?.attempts ?: 0, 0L)

    fun afterRestart(handover: Handover): Handover =
        if (handover.delivery == Delivery.SENDING) Handover(Delivery.UNSURE, handover.attempts, 0L) else handover

    fun isDue(handover: Handover, now: Long): Boolean = handover.delivery == Delivery.WAITING && now >= handover.retryAt

    fun blockReason(delivery: Delivery?): String? = when (delivery) {
        null -> null
        Delivery.UNSURE -> UNSURE_BLOCK
        else -> WAITING_BLOCK
    }

    fun label(delivery: Delivery?): String = when (delivery) {
        Delivery.WAITING -> WAITING_LABEL
        Delivery.UNSURE -> UNSURE_LABEL
        else -> ""
    }
}
