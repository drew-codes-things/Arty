package app.arty.core

fun interface Cancellable {
    fun cancel()
}

data class HeldSnapshot(val items: List<HeldItem>, val receivedAtMs: Long)

class HeldWatcher(
    private val read: () -> List<HeldItem>,
    private val onChange: (HeldSnapshot) -> Unit,
    private val schedule: (delayMs: Long, work: () -> Unit) -> Cancellable,
    private val clockMs: () -> Long = System::currentTimeMillis,
) {
    private var timer: Cancellable? = null
    private var turnActive = false
    private var foreground = true
    private var unavailable = false
    private var failures = 0
    private var last = HeldSnapshot(emptyList(), 0L)
    private var round = 0

    fun setTurnActive(active: Boolean) {
        turnActive = active
        refresh()
    }

    fun setForeground(visible: Boolean) {
        foreground = visible
        if (visible) {
            unavailable = false
            refresh()
            return
        }
        stopTimer()
        failures = 0
        last = HeldSnapshot(emptyList(), clockMs())
        onChange(last)
    }

    fun refresh() {
        stopTimer()
        if (!foreground || unavailable) return
        val thisRound = ++round
        val fresh = readOrNull()
        if (thisRound != round) return
        val snapshot = if (fresh != null) HeldSnapshot(fresh, clockMs()) else stillStoppable(last, clockMs())
        failures = if (fresh != null) 0 else failures + 1
        last = snapshot
        onChange(snapshot)
        if (unavailable) return
        val delay = nextDelayMs(snapshot.items.isNotEmpty(), turnActive, failures) ?: return
        timer = schedule(delay) { refresh() }
    }

    private fun stopTimer() {
        timer?.cancel()
        timer = null
    }

    private fun readOrNull(): List<HeldItem>? = try {
        HeldView.toShow(read())
    } catch (error: ArtyException) {
        if (error.status == NOT_THERE) unavailable = true
        null
    }

    companion object {
        const val HOLDS_POLL_MS = 1_000L
        const val TURN_POLL_MS = 5_000L
        const val MAX_RETRY_MS = 5_000L
        const val GRACE_SECONDS = 5.0
        const val UNCONFIRMED_KEEP_MS = 30_000L
        private const val NOT_THERE = 404
        private const val MS_PER_SECOND = 1000.0

        fun nextDelayMs(anyHeld: Boolean, turnActive: Boolean, failures: Int = 0): Long? {
            val base = when {
                anyHeld -> HOLDS_POLL_MS
                turnActive -> TURN_POLL_MS
                else -> return null
            }
            if (failures == 0) return base
            val backoff = base shl minOf(failures, MAX_DOUBLINGS)
            return minOf(backoff, MAX_RETRY_MS)
        }

        private const val MAX_DOUBLINGS = 3

        fun stillStoppable(snapshot: HeldSnapshot, nowMs: Long): HeldSnapshot {
            val elapsedMs = nowMs - snapshot.receivedAtMs
            val kept = snapshot.items.filter { item ->
                val left = item.secondsLeft ?: return@filter elapsedMs < UNCONFIRMED_KEEP_MS
                left - elapsedMs / MS_PER_SECOND > -GRACE_SECONDS
            }
            return HeldSnapshot(kept, snapshot.receivedAtMs)
        }
    }
}
