package app.arty.core

import app.arty.core.ArtyBoxVoiceTurn.MicOutcome
import app.arty.core.ArtyBoxVoiceTurn.Phase
import app.arty.core.ArtyBoxVoiceTurn.Start
import app.arty.core.ArtyBoxVoiceTurn.Stop
import kotlin.test.Test
import kotlin.test.assertEquals

class ArtyBoxVoiceTurnTest {
    @Test
    fun aQuickTapWhileThePermissionDialogIsOpenEndsTheTurnEmpty() {
        val turn = ArtyBoxVoiceTurn()
        assertEquals(Start.ASK_MIC, turn.start(hasMic = false))
        assertEquals(Stop.END_WITHOUT_SPEECH, turn.stop())
        assertEquals(Phase.IDLE, turn.phase)
        assertEquals(MicOutcome.NOT_WAITING, turn.micAnswered(granted = true))
    }

    @Test
    fun grantedPermissionStartsListeningAndRefusedOneEndsTheTurn() {
        val granted = ArtyBoxVoiceTurn()
        granted.start(hasMic = false)
        assertEquals(MicOutcome.LISTEN, granted.micAnswered(granted = true))
        assertEquals(Phase.LISTENING, granted.phase)
        val refused = ArtyBoxVoiceTurn()
        refused.start(hasMic = false)
        assertEquals(MicOutcome.REFUSED, refused.micAnswered(granted = false))
        assertEquals(Phase.IDLE, refused.phase)
    }

    @Test
    fun aSecondStartIsIgnoredWhileWaitingForTheMicOrListening() {
        val waiting = ArtyBoxVoiceTurn()
        waiting.start(hasMic = false)
        assertEquals(Start.IGNORE, waiting.start(hasMic = true))
        val listening = ArtyBoxVoiceTurn()
        listening.start(hasMic = true)
        assertEquals(Start.IGNORE, listening.start(hasMic = true))
    }

    @Test
    fun aStartAfterStopIsAcceptedSoAStuckRecogniserCannotWedgeTheNextPress() {
        val turn = ArtyBoxVoiceTurn()
        turn.start(hasMic = true)
        assertEquals(Stop.STOP_LISTENING, turn.stop())
        assertEquals(Phase.STOPPING, turn.phase)
        assertEquals(Start.LISTEN, turn.start(hasMic = true))
    }

    @Test
    fun stopWhenIdleAndEndedBringBackIdle() {
        val turn = ArtyBoxVoiceTurn()
        assertEquals(Stop.NOTHING, turn.stop())
        turn.start(hasMic = true)
        turn.ended()
        assertEquals(Phase.IDLE, turn.phase)
        assertEquals(Start.LISTEN, turn.start(hasMic = true))
    }

    @Test
    fun endedReportsWhetherATurnWasActive() {
        val turn = ArtyBoxVoiceTurn()
        assertEquals(false, turn.ended())
        turn.start(hasMic = false)
        assertEquals(true, turn.ended())
        turn.start(hasMic = true)
        turn.stop()
        assertEquals(true, turn.ended())
        assertEquals(false, turn.ended())
    }
}
