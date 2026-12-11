package app.arty.core

import org.json.JSONObject

object ArtyBoxVoice {
    const val BRIDGE_NAME = "ArtyBoxVoice"
    private const val TYPE = "type"
    private const val TEXT = "text"
    private const val ERROR = "error"
    private const val PARTIAL = "partial"
    private const val FINAL = "final"

    enum class Command(val wire: String) {
        START("start"),
        STOP("stop"),
    }

    enum class Failure(val wire: String) {
        NO_SPEECH("no-speech"),
        NOT_ALLOWED("not-allowed"),
        AUDIO_CAPTURE("audio-capture"),
        NETWORK("network"),
        ABORTED("aborted"),
        UNAVAILABLE("service-not-allowed"),
    }

    fun allowedOrigins(pageUrl: String): Set<String> = setOfNotNull(ArtyBoxLink.origin(pageUrl))

    fun command(message: String?): Command? = Command.entries.firstOrNull { it.wire == message }

    fun partial(text: String): String = reply(PARTIAL, TEXT, text)

    fun final(text: String): String = reply(FINAL, TEXT, text)

    fun error(failure: Failure): String = reply(ERROR, ERROR, failure.wire)

    private fun reply(type: String, field: String, value: String): String =
        JSONObject().put(TYPE, type).put(field, value).toString()
}
