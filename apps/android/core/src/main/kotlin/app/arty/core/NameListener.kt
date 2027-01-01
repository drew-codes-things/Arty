package app.arty.core

class NameHeard(val voice: ShortArray?)

class NameListener(private val spotter: WakeSpotter, private val keepsTheVoice: () -> Boolean) {
    private val gate = SpeechGate()
    private val before = ArrayDeque<ShortArray>()
    private var talk: Talk? = null
    private var speechRun = 0

    fun hear(samples: ShortArray): NameHeard? = SpeechGate.framesIn(samples).firstNotNullOfOrNull(::hearFrame)

    fun forget() {
        before.forEach { it.fill(0) }
        before.clear()
        talk?.forget()
        talk = null
        speechRun = 0
    }

    private fun hearFrame(frame: ShortArray): NameHeard? {
        val isSpeech = gate.isSpeech(frame)
        val going = talk ?: return waitForSpeech(frame, isSpeech)
        val heard = going.add(frame, isSpeech)
        if (heard != null || going.isOver) forget()
        return heard
    }

    private fun waitForSpeech(frame: ShortArray, isSpeech: Boolean): NameHeard? {
        before.addLast(frame)
        if (before.size > FRAMES_BEFORE) before.removeFirst().fill(0)
        speechRun = if (isSpeech) speechRun + 1 else 0
        if (speechRun < FRAMES_TO_BEGIN) return null
        val begun = Talk(keepsTheVoice()).also { talk = it }
        before.forEach { begun.add(it, isSpeech = true) }
        return null
    }

    private inner class Talk(keepsVoice: Boolean) {
        private val stream = spotter.Stream()
        private val voice = if (keepsVoice) VoiceKept() else null
        private var quietFrames = 0
        private var agreeing = 0
        private var hasHeardName = false
        val isOver: Boolean get() = quietFrames >= FRAMES_OF_QUIET

        fun add(frame: ShortArray, isSpeech: Boolean): NameHeard? {
            quietFrames = if (isSpeech) 0 else quietFrames + 1
            voice?.add(frame, hasHeardName)
            if (!hasHeardName) hasHeardName = isTheName(stream.add(frame)) || isOver && isTheName(stream.finish())
            if (!hasHeardName) return null
            if (voice == null) return NameHeard(null)
            return if (isOver || voice.isFull) NameHeard(voice.taken()) else null
        }

        fun forget() {
            voice?.forget()
        }

        private fun isTheName(scores: List<Float>): Boolean = scores.any { score ->
            agreeing = if (score >= WakeSpotter.THRESHOLD) agreeing + 1 else 0
            agreeing >= WINDOWS_THAT_AGREE
        }
    }

    private class VoiceKept {
        private val samples = ShortArray(MOST_VOICE_SAMPLES)
        private var size = 0
        val isFull: Boolean get() = size + SpeechGate.FRAME_SAMPLES > samples.size

        fun add(frame: ShortArray, hasHeardName: Boolean) {
            val tooMany = size + frame.size - WakeSpotter.WINDOW_SAMPLES
            if (!hasHeardName && tooMany > 0) {
                samples.copyInto(samples, 0, tooMany, size)
                size -= tooMany
            }
            frame.copyInto(samples, size)
            size += frame.size
        }

        fun taken(): ShortArray = samples.copyOf(size)

        fun forget() = samples.fill(0)
    }

    companion object {
        const val WINDOWS_THAT_AGREE = 2
        const val MOST_VOICE_SAMPLES = 8 * WakeSpotter.SAMPLE_RATE
        private const val FRAMES_BEFORE = 13
        private const val FRAMES_TO_BEGIN = 3
        private const val FRAMES_OF_QUIET = 27
    }
}
