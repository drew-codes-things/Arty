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
    private const val LOWEST_PORT = 1
    private const val HIGHEST_PORT = 65535
    private const val FIRST_SUCCESS = 200
    private const val CHARACTER_PATH = "/v1/artybox/character"
    private const val CHARACTERS_PATH = "/v1/artybox/characters"
    private val KEYED_PATHS = setOf("/v1/chat/completions", CHARACTER_PATH, CHARACTERS_PATH)
    private val KEYED_CHARACTER_PATH = Regex("^/v1/artybox/characters/[0-9a-f]{16}$")
    private val KEYED_POST_PATH =
        Regex("^/v1/(speech|artybox/memory/undo|chat/turns/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/stop)$")
    private val KEYED_GET_PATHS = setOf("/v1/artybox/jobs", "/v1/artybox/addons", "/v1/artybox/memory", "/v1/artybox/memory/facts")
    private val KEYED_ADDON_PATH = Regex("^/v1/artybox/addons/[0-9a-f]{16}$")
    private val KEYED_FACT_PATH = Regex("^/v1/artybox/memory/facts/[0-9a-f]{32}$")
    private val KEYED_FACT_METHODS = setOf("PATCH", "DELETE")
    private const val KEYED_GET_METHOD = "GET"
    private const val KEYED_POST_METHOD = "POST"
    private val WEB_SCHEMES = setOf("http", "https")
    private val PRINTABLE_ASCII = Regex("^[\\x20-\\x7E]+$")

    fun page(config: ArtyConfig): String = config.baseUrl.trim().trimEnd('/') + PATH

    fun url(config: ArtyConfig): String = "${page(config)}?$NATIVE_QUERY"

    fun accessHeaders(config: ArtyConfig): Map<String, String> =
        if (config.accessClientId.isBlank() || config.accessClientSecret.isBlank()) emptyMap()
        else mapOf("CF-Access-Client-Id" to config.accessClientId, "CF-Access-Client-Secret" to config.accessClientSecret)

    fun headersFor(config: ArtyConfig, pageUrl: String, target: String, method: String = "GET"): Map<String, String> {
        if (!isSameHost(pageUrl, target)) return emptyMap()
        val uri = parse(target)
        val keyed = isKeyedPath(uri?.rawPath) || isKeyedGet(uri, method) || isKeyedPost(uri, method) || isKeyedFactChange(uri, method)
        return if (keyed) accessHeaders(config) + (KEY_HEADER to "Bearer ${config.apiKey}") else accessHeaders(config)
    }

    private fun isKeyedPath(rawPath: String?): Boolean =
        rawPath != null && (rawPath in KEYED_PATHS || KEYED_CHARACTER_PATH.matches(rawPath))

    private fun isPlainPath(uri: URI): Boolean = uri.rawQuery == null && uri.rawFragment == null

    private fun isKeyedGet(uri: URI?, method: String): Boolean =
        uri != null && method == KEYED_GET_METHOD && isPlainPath(uri) &&
            (uri.rawPath in KEYED_GET_PATHS || KEYED_ADDON_PATH.matches(uri.rawPath.orEmpty()))

    private fun isKeyedPost(uri: URI?, method: String): Boolean =
        uri != null && method == KEYED_POST_METHOD && isPlainPath(uri) && KEYED_POST_PATH.matches(uri.rawPath.orEmpty())

    private fun isKeyedFactChange(uri: URI?, method: String): Boolean =
        uri != null && method in KEYED_FACT_METHODS && isPlainPath(uri) && KEYED_FACT_PATH.matches(uri.rawPath.orEmpty())

    fun staysOnArtyBox(pageUrl: String, target: String): Boolean =
        isSameHost(pageUrl, target) && parse(target)?.path.orEmpty().startsWith(PATH)

    fun isSameHost(pageUrl: String, target: String): Boolean {
        val page = parse(pageUrl) ?: return false
        val next = parse(target) ?: return false
        val nextScheme = next.scheme?.lowercase()
        return nextScheme in WEB_SCHEMES && nextScheme == page.scheme?.lowercase() && next.userInfo == null &&
            next.host.equals(page.host, ignoreCase = true) && portOf(next) == portOf(page)
    }

    fun origin(pageUrl: String): String? {
        val page = parse(pageUrl) ?: return null
        val scheme = page.scheme?.lowercase()?.takeIf { it in WEB_SCHEMES } ?: return null
        if (page.userInfo != null) return null
        val host = page.host.lowercase()
        val port = portOf(page)
        if (port !in LOWEST_PORT..HIGHEST_PORT) return null
        return if (port == defaultPortOf(scheme)) "$scheme://$host" else "$scheme://$host:$port"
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

    private fun portOf(uri: URI): Int = if (uri.port != -1) uri.port else defaultPortOf(uri.scheme?.lowercase())

    private fun defaultPortOf(scheme: String?): Int = if (scheme == "https") 443 else 80
}
