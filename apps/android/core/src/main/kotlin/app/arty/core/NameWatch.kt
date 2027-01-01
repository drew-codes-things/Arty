package app.arty.core

enum class WakePause(val words: String) {
    Call("Paused during a call."),
    OtherApp("Paused while something else uses the microphone."),
    ArtySpeaks("Paused while Arty is talking with you."),
    BatterySaver("Paused while battery saver is on."),
}

data class WakeConditions(val isInCall: Boolean, val isAnotherRecording: Boolean, val isArtyBusy: Boolean, val isSavingBattery: Boolean) {
    val pause: WakePause? get() = when {
        isInCall -> WakePause.Call
        isAnotherRecording -> WakePause.OtherApp
        isArtyBusy -> WakePause.ArtySpeaks
        isSavingBattery -> WakePause.BatterySaver
        else -> null
    }
}

interface WakeEar {
    fun open(): Boolean
    fun read(): ShortArray?
    fun close()
}

class NameWatch(
    private val ear: WakeEar,
    private val listener: NameListener,
    private val conditions: () -> WakeConditions,
    private val tell: (String) -> Unit,
    private val onName: (NameHeard) -> Unit,
    private val sleep: (Long) -> Unit,
) {
    private var isOpen = false

    fun runUntil(isStopped: () -> Boolean) {
        try {
            while (!isStopped()) step()
        } finally {
            close()
        }
    }

    private fun step() {
        val pause = conditions().pause
        if (pause != null) return rest(pause.words)
        if (!isOpen && !ear.open()) return rest(HeyArtyWords.MICROPHONE_BUSY)
        if (!isOpen) tell(HeyArtyWords.LISTENING)
        isOpen = true
        repeat(READS_PER_LOOK) {
            val samples = ear.read() ?: return rest(HeyArtyWords.MICROPHONE_BUSY)
            val heard = listener.hear(samples) ?: return@repeat
            close()
            onName(heard)
            heard.voice?.fill(0)
            return sleep(AFTER_THE_NAME_MS)
        }
    }

    private fun rest(why: String) {
        close()
        tell(why)
        sleep(LOOK_AGAIN_MS)
    }

    private fun close() {
        if (isOpen) ear.close()
        isOpen = false
        listener.forget()
    }

    companion object {
        const val READ_SAMPLES = 10 * SpeechGate.FRAME_SAMPLES
        const val READS_PER_LOOK = 3
        const val LOOK_AGAIN_MS = 2_000L
        const val AFTER_THE_NAME_MS = 6_000L
    }
}
