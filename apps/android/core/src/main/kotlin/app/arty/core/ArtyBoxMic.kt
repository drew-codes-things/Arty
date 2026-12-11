package app.arty.core

object ArtyBoxMic {
    const val AUDIO_CAPTURE = "android.webkit.resource.AUDIO_CAPTURE"

    fun grantable(page: String, origin: String, requested: List<String>): List<String> {
        if (!ArtyBoxLink.isSameHost(page, origin)) return emptyList()
        return requested.filter { it == AUDIO_CAPTURE }.distinct()
    }
}
