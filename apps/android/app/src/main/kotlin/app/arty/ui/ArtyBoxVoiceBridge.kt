package app.arty.ui

import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.SpeechRecognizer
import android.util.Log
import android.webkit.WebView
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import app.arty.core.ArtyBoxLink
import app.arty.core.ArtyBoxVoice
import app.arty.core.ArtyBoxVoiceTurn

private const val LOG_TAG = "ArtyBox"

internal class ArtyBoxVoiceBridge(private val context: Context, private val page: String) : WebViewCompat.WebMessageListener {
    var hasMic: () -> Boolean = { false }
    var requestMic: () -> Unit = {}
    private var attached = false
    private var reply: JavaScriptReplyProxy? = null
    private var recognizer: SpeechRecognizer? = null
    private val turn = ArtyBoxVoiceTurn()

    fun attach(webView: WebView) {
        val origins = ArtyBoxVoice.allowedOrigins(page)
        if (origins.isEmpty() || !WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        try {
            WebViewCompat.addWebMessageListener(webView, ArtyBoxVoice.BRIDGE_NAME, origins, this)
        } catch (error: IllegalArgumentException) {
            Log.w(LOG_TAG, "voice bridge skipped: ${error.javaClass.simpleName}")
            return
        }
        attached = true
    }

    fun detach(webView: WebView) {
        if (attached) WebViewCompat.removeWebMessageListener(webView, ArtyBoxVoice.BRIDGE_NAME)
        attached = false
        reply = null
        turn.ended()
        dropRecognizer()
    }

    fun halt() {
        val wasActive = turn.ended()
        dropRecognizer()
        if (wasActive) send(ArtyBoxVoice.final(""))
    }

    override fun onPostMessage(view: WebView, message: WebMessageCompat, sourceOrigin: Uri, isMainFrame: Boolean, replyProxy: JavaScriptReplyProxy) {
        val fromArtyBox = isMainFrame && ArtyBoxLink.isSameHost(page, sourceOrigin.toString())
        if (!fromArtyBox || message.type != WebMessageCompat.TYPE_STRING) return
        when (ArtyBoxVoice.command(message.data)) {
            ArtyBoxVoice.Command.START -> start(replyProxy)
            ArtyBoxVoice.Command.STOP -> stop()
            null -> Unit
        }
    }

    fun micAnswered(granted: Boolean) {
        when (turn.micAnswered(granted)) {
            ArtyBoxVoiceTurn.MicOutcome.LISTEN -> listen()
            ArtyBoxVoiceTurn.MicOutcome.REFUSED -> send(ArtyBoxVoice.error(ArtyBoxVoice.Failure.NOT_ALLOWED))
            ArtyBoxVoiceTurn.MicOutcome.NOT_WAITING -> Unit
        }
    }

    private fun start(replyProxy: JavaScriptReplyProxy) {
        when (turn.start(hasMic())) {
            ArtyBoxVoiceTurn.Start.IGNORE -> return
            ArtyBoxVoiceTurn.Start.LISTEN -> {
                reply = replyProxy
                dropRecognizer()
                listen()
            }
            ArtyBoxVoiceTurn.Start.ASK_MIC -> {
                reply = replyProxy
                dropRecognizer()
                requestMic()
            }
        }
    }

    private fun stop() {
        when (turn.stop()) {
            ArtyBoxVoiceTurn.Stop.END_WITHOUT_SPEECH -> send(ArtyBoxVoice.final(""))
            ArtyBoxVoiceTurn.Stop.STOP_LISTENING -> recognizer?.stopListening()
            ArtyBoxVoiceTurn.Stop.NOTHING -> Unit
        }
    }

    private fun listen() {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            turn.ended()
            return send(ArtyBoxVoice.error(ArtyBoxVoice.Failure.UNAVAILABLE))
        }
        val session = SpeechRecognizer.createSpeechRecognizer(context)
        recognizer = session
        session.setRecognitionListener(SessionListener(session))
        session.startListening(listeningIntent())
    }

    private fun dropRecognizer() {
        recognizer?.destroy()
        recognizer = null
    }

    private fun send(json: String) {
        reply?.postMessage(json)
    }

    private fun finish(session: SpeechRecognizer, json: String) {
        if (recognizer !== session) return
        turn.ended()
        dropRecognizer()
        send(json)
    }

    private inner class SessionListener(private val session: SpeechRecognizer) : RecognitionListener {
        override fun onPartialResults(partialResults: Bundle?) {
            if (recognizer !== session) return
            firstHeard(partialResults)?.let { send(ArtyBoxVoice.partial(it)) }
        }

        override fun onResults(results: Bundle?) = finish(session, ArtyBoxVoice.final(firstHeard(results).orEmpty()))

        override fun onError(error: Int) = finish(session, ArtyBoxVoice.error(failureFor(error)))

        override fun onReadyForSpeech(params: Bundle?) = Unit
        override fun onBeginningOfSpeech() = Unit
        override fun onRmsChanged(rmsdB: Float) = Unit
        override fun onBufferReceived(buffer: ByteArray?) = Unit
        override fun onEndOfSpeech() = Unit
        override fun onEvent(eventType: Int, params: Bundle?) = Unit
    }
}

internal fun firstHeard(results: Bundle?): String? =
    results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()

internal fun failureFor(error: Int): ArtyBoxVoice.Failure = when (error) {
    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> ArtyBoxVoice.Failure.NO_SPEECH
    SpeechRecognizer.ERROR_CLIENT -> ArtyBoxVoice.Failure.ABORTED
    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> ArtyBoxVoice.Failure.NOT_ALLOWED
    SpeechRecognizer.ERROR_AUDIO -> ArtyBoxVoice.Failure.AUDIO_CAPTURE
    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT, SpeechRecognizer.ERROR_SERVER -> ArtyBoxVoice.Failure.NETWORK
    else -> ArtyBoxVoice.Failure.UNAVAILABLE
}
