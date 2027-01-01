package app.arty.core

import kotlin.concurrent.thread

class NameListening(
    private val openSpotter: () -> WakeSpotter?,
    private val watchWith: (WakeSpotter) -> NameWatch,
    private val canShowNotice: () -> Boolean,
    private val giveUp: (String) -> Unit,
    private val closeVoiceModel: () -> Unit,
) {
    private var listening: Thread? = null
    @Volatile var isStopped = false; private set
    val isRunning: Boolean get() = listening != null

    fun start() {
        if (isRunning || isStopped) return
        listening = thread(name = "arty-name", isDaemon = true) {
            val why = listenUntilOver()
            if (!isStopped) giveUp(why)
        }
    }

    fun stop() {
        isStopped = true
        listening?.interrupt()
    }

    private fun listenUntilOver(): String {
        val spotter = openSpotter() ?: return HeyArtyWords.NO_MODEL
        try {
            spotter.use { watchWith(it).runUntil { isStopped || !canShowNotice() } }
        } catch (_: InterruptedException) {
            isStopped = true
        } finally {
            closeVoiceModel()
        }
        return HeyArtyWords.NEEDS_NOTICE
    }
}
