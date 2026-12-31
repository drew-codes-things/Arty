package android.speech

import android.content.Context
import android.content.Intent

class SpeechRecognizer private constructor() {
    val calls = mutableListOf<String>()
    var listener: RecognitionListener? = null

    fun setRecognitionListener(listener: RecognitionListener?) {
        this.listener = listener
    }

    fun startListening(intent: Intent?) {
        calls += "start"
    }

    fun stopListening() {
        calls += "stop"
    }

    fun destroy() {
        calls += "destroy"
    }

    companion object {
        const val RESULTS_RECOGNITION = "results_recognition"
        const val ERROR_NETWORK_TIMEOUT = 1
        const val ERROR_NETWORK = 2
        const val ERROR_AUDIO = 3
        const val ERROR_SERVER = 4
        const val ERROR_CLIENT = 5
        const val ERROR_SPEECH_TIMEOUT = 6
        const val ERROR_NO_MATCH = 7
        const val ERROR_RECOGNIZER_BUSY = 8
        const val ERROR_INSUFFICIENT_PERMISSIONS = 9
        val made = mutableListOf<SpeechRecognizer>()
        var isThere = true

        @JvmStatic
        fun createSpeechRecognizer(context: Context?): SpeechRecognizer = SpeechRecognizer().also { made += it }

        @JvmStatic
        fun isRecognitionAvailable(context: Context?): Boolean = isThere
    }
}
