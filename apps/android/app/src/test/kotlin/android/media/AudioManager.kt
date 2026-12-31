package android.media

class AudioManager {
    var mode = 0

    companion object {
        const val MODE_NORMAL = 0
        const val MODE_RINGTONE = 1
        const val MODE_IN_CALL = 2
        const val MODE_IN_COMMUNICATION = 3
    }
}
