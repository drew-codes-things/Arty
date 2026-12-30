package app.arty.core

data class Spoken(val text: String, val isBusyLine: Boolean = false)

class SpeechQueue {
    private val queued = LinkedHashMap<String, Spoken>()

    fun startOver() = queued.clear()

    fun add(utterance: String, spoken: Spoken) {
        queued[utterance] = spoken
    }

    fun finished(utterance: String?) {
        queued.remove(utterance)
    }

    fun stop(): List<Spoken>? {
        val stopped = queued.values.toList()
        queued.clear()
        return if (stopped.firstOrNull()?.isBusyLine == true) stopped.drop(1) else null
    }
}
