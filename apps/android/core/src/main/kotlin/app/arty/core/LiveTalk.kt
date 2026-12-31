package app.arty.core

enum class TalkWay { PhoneWindow, InPage, NoRecogniser, NoMicrophone }

interface LiveEar {
    interface Listener {
        fun partly(text: String)
        fun said(text: String)
        fun failed(failure: ArtyBoxVoice.Failure)
    }

    fun open(listener: Listener)
    fun finish()
    fun close()
}

class LiveTalk(
    private val ear: LiveEar,
    private val onWords: (String?) -> Unit,
    private val onSaid: (String) -> Unit,
    private val onNotice: (String) -> Unit,
) {
    private var turn: Turn? = null

    fun press() {
        val current = turn
        when {
            current == null -> start()
            current.isFinishing -> cancel()
            else -> {
                current.isFinishing = true
                ear.finish()
            }
        }
    }

    fun cancel() {
        if (turn != null) end()
    }

    private fun start() {
        val started = Turn()
        turn = started
        onWords("")
        ear.open(started)
    }

    private fun end() {
        turn = null
        ear.close()
        onWords(null)
    }

    private inner class Turn : LiveEar.Listener {
        var isFinishing = false

        override fun partly(text: String) {
            if (turn === this) onWords(text)
        }

        override fun said(text: String) {
            if (text.isBlank()) return failed(ArtyBoxVoice.Failure.NO_SPEECH)
            if (turn !== this) return
            end()
            onSaid(text.trim())
        }

        override fun failed(failure: ArtyBoxVoice.Failure) {
            if (turn !== this) return
            end()
            problem(failure)?.let(onNotice)
        }
    }

    companion object {
        const val LISTENING = "Listening"
        const val STOP_LISTENING = "Stop listening"
        const val NO_RECOGNISER = "No speech recogniser on this phone. Install or enable Google speech services."
        const val NO_MICROPHONE =
            "Arty may not use the microphone. Allow it for Arty in Settings, or use the microphone of your keyboard while the camera is on."

        fun way(isSignUp: Boolean, canListen: Boolean, isMicAllowed: Boolean): TalkWay = when {
            !isSignUp -> TalkWay.PhoneWindow
            !canListen -> TalkWay.NoRecogniser
            !isMicAllowed -> TalkWay.NoMicrophone
            else -> TalkWay.InPage
        }

        fun problem(failure: ArtyBoxVoice.Failure): String? = when (failure) {
            ArtyBoxVoice.Failure.NO_SPEECH -> "Arty heard nothing. Press the microphone to try again."
            ArtyBoxVoice.Failure.NOT_ALLOWED -> NO_MICROPHONE
            ArtyBoxVoice.Failure.NETWORK -> "The speech recogniser has no connection. Try again."
            ArtyBoxVoice.Failure.AUDIO_CAPTURE, ArtyBoxVoice.Failure.UNAVAILABLE -> "The speech recogniser stopped. Press the microphone to try again."
            ArtyBoxVoice.Failure.ABORTED -> null
        }
    }
}
