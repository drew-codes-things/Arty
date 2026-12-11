package app.arty.core

class ArtyBoxVoiceTurn {
    enum class Phase { IDLE, WAITING_FOR_MIC, LISTENING, STOPPING }
    enum class Start { IGNORE, LISTEN, ASK_MIC }
    enum class Stop { NOTHING, STOP_LISTENING, END_WITHOUT_SPEECH }
    enum class MicOutcome { NOT_WAITING, LISTEN, REFUSED }

    var phase = Phase.IDLE
        private set

    fun start(hasMic: Boolean): Start {
        if (phase == Phase.WAITING_FOR_MIC || phase == Phase.LISTENING) return Start.IGNORE
        if (!hasMic) {
            phase = Phase.WAITING_FOR_MIC
            return Start.ASK_MIC
        }
        phase = Phase.LISTENING
        return Start.LISTEN
    }

    fun stop(): Stop = when (phase) {
        Phase.WAITING_FOR_MIC -> {
            phase = Phase.IDLE
            Stop.END_WITHOUT_SPEECH
        }
        Phase.LISTENING -> {
            phase = Phase.STOPPING
            Stop.STOP_LISTENING
        }
        else -> Stop.NOTHING
    }

    fun micAnswered(granted: Boolean): MicOutcome {
        if (phase != Phase.WAITING_FOR_MIC) return MicOutcome.NOT_WAITING
        if (granted) {
            phase = Phase.LISTENING
            return MicOutcome.LISTEN
        }
        phase = Phase.IDLE
        return MicOutcome.REFUSED
    }

    fun ended(): Boolean {
        val wasActive = phase != Phase.IDLE
        phase = Phase.IDLE
        return wasActive
    }
}
