package app.arty.ui

import android.speech.SpeechRecognizer
import app.arty.core.ArtyBoxVoice
import kotlin.test.Test
import kotlin.test.assertEquals

class ArtyBoxVoiceFailureTest {
    @Test
    fun aClientSideAbortIsReportedAsAbortedSoThePageStaysQuiet() {
        assertEquals(ArtyBoxVoice.Failure.ABORTED, failureFor(SpeechRecognizer.ERROR_CLIENT))
    }

    @Test
    fun otherErrorsKeepTheirMeaning() {
        assertEquals(ArtyBoxVoice.Failure.NO_SPEECH, failureFor(SpeechRecognizer.ERROR_NO_MATCH))
        assertEquals(ArtyBoxVoice.Failure.NO_SPEECH, failureFor(SpeechRecognizer.ERROR_SPEECH_TIMEOUT))
        assertEquals(ArtyBoxVoice.Failure.NOT_ALLOWED, failureFor(SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS))
        assertEquals(ArtyBoxVoice.Failure.AUDIO_CAPTURE, failureFor(SpeechRecognizer.ERROR_AUDIO))
        assertEquals(ArtyBoxVoice.Failure.NETWORK, failureFor(SpeechRecognizer.ERROR_SERVER))
        assertEquals(ArtyBoxVoice.Failure.UNAVAILABLE, failureFor(SpeechRecognizer.ERROR_RECOGNIZER_BUSY))
    }
}
