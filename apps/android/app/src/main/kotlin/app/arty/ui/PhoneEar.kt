package app.arty.ui

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.SpeechRecognizer
import app.arty.core.LiveEar

class PhoneEar(private val context: Context, private val intent: () -> Intent = ::listeningIntent) : LiveEar {
    private var recognizer: SpeechRecognizer? = null

    override fun open(listener: LiveEar.Listener) {
        val session = SpeechRecognizer.createSpeechRecognizer(context)
        recognizer = session
        session.setRecognitionListener(Heard(listener))
        session.startListening(intent())
    }

    override fun finish() {
        recognizer?.stopListening()
    }

    override fun close() {
        recognizer?.destroy()
        recognizer = null
    }

    private class Heard(private val listener: LiveEar.Listener) : RecognitionListener {
        override fun onPartialResults(partialResults: Bundle?) {
            firstHeard(partialResults)?.let(listener::partly)
        }

        override fun onResults(results: Bundle?) = listener.said(firstHeard(results).orEmpty())
        override fun onError(error: Int) = listener.failed(failureFor(error))
        override fun onReadyForSpeech(params: Bundle?) = Unit
        override fun onBeginningOfSpeech() = Unit
        override fun onRmsChanged(rmsdB: Float) = Unit
        override fun onBufferReceived(buffer: ByteArray?) = Unit
        override fun onEndOfSpeech() = Unit
        override fun onEvent(eventType: Int, params: Bundle?) = Unit
    }
}
