package app.arty.core

class LiveSending {
    private var isOver = false
    private var hangUp: () -> Unit = {}

    @Synchronized
    fun requireOn() {
        if (isOver) throw ArtyException(0, LiveCameraWords.OFF, neverSent = true)
    }

    @Synchronized
    fun begin(hangUp: () -> Unit = {}) {
        requireOn()
        this.hangUp = hangUp
    }

    fun end() {
        val hangUpNow = synchronized(this) {
            isOver = true
            hangUp
        }
        hangUpNow()
    }
}
