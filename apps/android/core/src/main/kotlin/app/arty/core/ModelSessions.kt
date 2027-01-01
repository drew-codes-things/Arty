package app.arty.core

class KeptVoiceModel(private val open: (VoiceModelFile) -> SpeakerModel?) {
    private var voice: SpeakerModel? = null

    @Synchronized
    fun of(file: VoiceModelFile): SpeakerModel? = voice ?: (if (file.isHere) open(file) else null).also { voice = it }

    @Synchronized
    fun forget() {
        voice?.close()
        voice = null
    }
}

inline fun <S : AutoCloseable, T> S.closedUnless(step: (S) -> T): T {
    var isDone = false
    try {
        return step(this).also { isDone = true }
    } finally {
        if (!isDone) close()
    }
}
