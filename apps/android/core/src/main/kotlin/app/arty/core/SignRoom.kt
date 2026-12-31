package app.arty.core

class SignRoom(
    private val schedule: (delayMs: Long, work: () -> Unit) -> Cancellable,
    private val onChange: (isTaken: Boolean) -> Unit,
) {
    private var isSignUp = false
    private var emptying: Cancellable? = null
    private var height = 0

    val signBottom: Int get() = if (isSignUp) height else 0
    val emptyHeight: Int get() = if (isSignUp) 0 else height

    fun measured(height: Int) {
        this.height = height
    }

    fun show(isUp: Boolean) {
        if (isUp == isSignUp) return
        isSignUp = isUp
        emptying?.cancel()
        emptying = null
        if (isUp) onChange(true) else emptying = schedule(KEPT_MS) { onChange(false) }
    }

    fun clear() {
        isSignUp = false
        emptying?.cancel()
        emptying = null
        onChange(false)
    }

    companion object {
        const val KEPT_MS = 2_000L
    }
}
