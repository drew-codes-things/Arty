package app.arty.core

data class BusyLine(val id: Long, val text: String)

class SpokenTurn {
    private var lastSaid = 0L
    private var hasReplyBegun = false

    fun lineToSay(job: ChatJob, isReadAloud: Boolean, isSpeaking: Boolean): BusyLine? {
        if (!job.partial.isNullOrBlank() || job.finished) hasReplyBegun = true
        val line = job.busyLine ?: return null
        if (hasReplyBegun || !isReadAloud || isSpeaking || line.id <= lastSaid) return null
        lastSaid = line.id
        return line
    }

    fun pollMs(isReadAloud: Boolean): Long = if (isReadAloud && !hasReplyBegun) FIRST_WORDS_POLL_MS else POLL_MS

    companion object {
        const val POLL_MS = 1_500L
        const val FIRST_WORDS_POLL_MS = 500L

        fun caption(isThinking: Boolean, partialReply: String?, busyLine: String?, lastReply: String): String =
            if (isThinking) partialReply ?: busyLine.orEmpty() else lastReply
    }
}
