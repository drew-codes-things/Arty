package app.arty.core

object SentenceRecorder {
    const val MOST_SAMPLES = 12 * WakeSpotter.SAMPLE_RATE
    private const val FRAMES_OF_QUIET = 40
    private const val FRAMES_OF_SPEECH = 15

    fun record(ear: WakeEar, isStopped: () -> Boolean): ShortArray? {
        if (!ear.open()) return null
        try {
            return listen(ear, isStopped)
        } finally {
            ear.close()
        }
    }

    private fun listen(ear: WakeEar, isStopped: () -> Boolean): ShortArray? {
        val samples = ShortArray(MOST_SAMPLES)
        val gate = SpeechGate()
        var size = 0
        var speech = 0
        var quiet = 0
        while (!isStopped()) {
            for (frame in SpeechGate.framesIn(ear.read() ?: return null)) {
                val isSpeech = gate.isSpeech(frame)
                if (isSpeech) speech++
                quiet = if (isSpeech) 0 else quiet + 1
                frame.copyInto(samples, size)
                size += frame.size
                if (size == samples.size || speech >= FRAMES_OF_SPEECH && quiet >= FRAMES_OF_QUIET) return samples.copyOf(size).also { samples.fill(0) }
            }
        }
        samples.fill(0)
        return null
    }
}
