package app.arty.core

import java.net.URI
import java.net.URISyntaxException

object ArtyBoxLink {
    const val PATH = "/artybox/"
    const val NATIVE_QUERY = "native=1"
    const val HELD_BODY_HEADER = "X-ArtyBox-Body"
    const val BAD_GATEWAY = 502
    private const val KEY_HEADER = "Authorization"
    private const val DEFAULT_REASON = "OK"
    private const val ERROR_REASON = "Error"
    private const val UNREADABLE_ADDRESS = "(unreadable address)"
    private const val FIRST_REDIRECT = 300
    private const val FIRST_CLIENT_ERROR = 400
    private const val LOWEST_STATUS = 100
    private const val HIGHEST_STATUS = 599
    private const val FIRST_SUCCESS = 200
    private val KEYED_PATHS = setOf("/v1/chat/completions", "${PATH}avatar.vrm")
    private val WEB_SCHEMES = setOf("http", "https")
    private val PRINTABLE_ASCII = Regex("^[\\x20-\\x7E]+$")

    fun page(config: ArtyConfig): String = config.baseUrl.trim().trimEnd('/') + PATH

    fun url(config: ArtyConfig): String = "${page(config)}?$NATIVE_QUERY"

    fun accessHeaders(config: ArtyConfig): Map<String, String> =
        if (config.accessClientId.isBlank() || config.accessClientSecret.isBlank()) emptyMap()
        else mapOf("CF-Access-Client-Id" to config.accessClientId, "CF-Access-Client-Secret" to config.accessClientSecret)

    fun headersFor(config: ArtyConfig, pageUrl: String, target: String): Map<String, String> {
        if (!isSameHost(pageUrl, target)) return emptyMap()
        val keyed = parse(target)?.rawPath in KEYED_PATHS
        return if (keyed) accessHeaders(config) + (KEY_HEADER to "Bearer ${config.apiKey}") else accessHeaders(config)
    }

    fun staysOnArtyBox(pageUrl: String, target: String): Boolean =
        isSameHost(pageUrl, target) && parse(target)?.path.orEmpty().startsWith(PATH)

    fun isSameHost(pageUrl: String, target: String): Boolean {
        val page = parse(pageUrl) ?: return false
        val next = parse(target) ?: return false
        return next.scheme in WEB_SCHEMES && next.scheme == page.scheme && next.userInfo == null &&
            next.host == page.host && portOf(next) == portOf(page)
    }

    fun logPath(target: String): String = parse(target)?.rawPath?.ifEmpty { "/" } ?: UNREADABLE_ADDRESS

    fun passableStatus(status: Int): Int {
        val outOfRange = status < LOWEST_STATUS || status > HIGHEST_STATUS
        val redirect = status in FIRST_REDIRECT until FIRST_CLIENT_ERROR
        return if (outOfRange || redirect) BAD_GATEWAY else status
    }

    fun reasonPhrase(message: String?, status: Int): String {
        val trimmed = message?.trim().orEmpty()
        if (trimmed.isEmpty()) return if (status in FIRST_SUCCESS until FIRST_REDIRECT) DEFAULT_REASON else ERROR_REASON
        return if (PRINTABLE_ASCII.matches(trimmed)) trimmed else ERROR_REASON
    }

    private fun parse(text: String): URI? = try {
        URI(text.trim()).takeIf { it.host != null }
    } catch (error: URISyntaxException) {
        null
    }

    private fun portOf(uri: URI): Int = if (uri.port != -1) uri.port else if (uri.scheme == "https") 443 else 80
}
