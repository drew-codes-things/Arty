package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ArtyBoxLinkTest {
    private val home = ArtyConfig("http://192.0.2.7:8081/", "k-123")
    private val away = ArtyConfig("https://arty.example.com", "k-123", "abc.access", "s-456")
    private val homePage = "http://192.0.2.7:8081/artybox/"
    private val awayPage = "https://arty.example.com/artybox/"

    @Test
    fun theBarePageIsOnTheBrainsOwnAddress() {
        assertEquals(homePage, ArtyBoxLink.page(home))
        assertEquals(awayPage, ArtyBoxLink.page(away))
    }

    @Test
    fun theOpenedAddressCarriesOnlyTheNativeFlag() {
        assertEquals("https://arty.example.com/artybox/?native=1", ArtyBoxLink.url(away))
        for (secret in listOf("k-123", "abc.access", "s-456", "#")) assertFalse(ArtyBoxLink.url(away).contains(secret), secret)
    }

    @Test
    fun accessHeadersNeedBothHalves() {
        assertEquals(mapOf("CF-Access-Client-Id" to "abc.access", "CF-Access-Client-Secret" to "s-456"), ArtyBoxLink.accessHeaders(away))
        assertTrue(ArtyBoxLink.accessHeaders(home).isEmpty())
        assertTrue(ArtyBoxLink.accessHeaders(ArtyConfig("https://a.example", "k", "id", "")).isEmpty())
    }

    @Test
    fun theKeyGoesOnlyToTheChatAndCharacterPathsOfTheSameHost() {
        val key = mapOf("Authorization" to "Bearer k-123")
        assertEquals(key, ArtyBoxLink.headersFor(home, homePage, "http://192.0.2.7:8081/v1/chat/completions"))
        assertEquals(key, ArtyBoxLink.headersFor(home, homePage, "http://192.0.2.7:8081/v1/artybox/character"))
        for (other in listOf(
            "http://192.0.2.7:8081/artybox/", "http://192.0.2.7:8081/artybox/assets/x.js", "http://192.0.2.7:8081/v1/memory",
            "http://192.0.2.7:8081/artybox/avatar.vrm", "http://192.0.2.7:8081/v1/artybox/character/x", "http://192.0.2.7:8081/v1/artybox/addons",
            "http://192.0.2.7:8081/v1/chat/completions/x", "http://192.0.2.7:9999/v1/chat/completions", "https://192.0.2.7:8081/v1/chat/completions",
            "http://192.0.2.7.evil.test:8081/v1/chat/completions", "http://192.0.2.7:8081@evil.test/v1/chat/completions", "not a url",
        )) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, other).isEmpty(), other)
        }
    }

    @Test
    fun theKeyGoesToTheOwnerCharactersListAndToACharacterIdFromItAndNoWider() {
        val key = mapOf("Authorization" to "Bearer k-123")
        val id = "0123456789abcdef"
        assertEquals(key, ArtyBoxLink.headersFor(home, homePage, "http://192.0.2.7:8081/v1/artybox/characters"))
        assertEquals(key, ArtyBoxLink.headersFor(home, homePage, "http://192.0.2.7:8081/v1/artybox/characters/$id"))
        for (other in listOf(
            "http://192.0.2.7:8081/v1/artybox/characters/", "http://192.0.2.7:8081/v1/artybox/characters/$id/x",
            "http://192.0.2.7:8081/v1/artybox/characters/${id.uppercase()}", "http://192.0.2.7:8081/v1/artybox/characters/${id}0",
            "http://192.0.2.7:8081/v1/artybox/characters/x", "http://192.0.2.7:8081/v1/artybox/characters/%2e%2e",
            "http://192.0.2.7:8081/artybox/v1/artybox/characters/$id", "http://192.0.2.7:9999/v1/artybox/characters/$id",
            "http://192.0.2.7:8081/v1/artybox/charactersx",
        )) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, other).isEmpty(), other)
        }
    }

    @Test
    fun awayTheAccessTokenGoesToEveryRequestOnTheHostAndTheKeyOnlyToTheApiPaths() {
        assertEquals(ArtyBoxLink.accessHeaders(away), ArtyBoxLink.headersFor(away, awayPage, "https://arty.example.com/artybox/assets/x.js"))
        assertEquals(ArtyBoxLink.accessHeaders(away) + ("Authorization" to "Bearer k-123"), ArtyBoxLink.headersFor(away, awayPage, "https://arty.example.com/v1/chat/completions"))
        assertEquals(ArtyBoxLink.accessHeaders(away) + ("Authorization" to "Bearer k-123"), ArtyBoxLink.headersFor(away, awayPage, "https://arty.example.com/v1/artybox/character"))
        assertTrue(ArtyBoxLink.headersFor(away, awayPage, "https://cdn.example.com/x.js").isEmpty())
    }

    @Test
    fun theWebViewMayOnlyStayOnArtyBoxOfTheSameBrain() {
        assertTrue(ArtyBoxLink.staysOnArtyBox(awayPage, "https://arty.example.com/artybox/assets/x.js"))
        assertTrue(ArtyBoxLink.staysOnArtyBox(awayPage, "https://arty.example.com:443/artybox/"))
        for (target in listOf(
            "https://arty.example.com/ios/", "https://other.example/artybox/", "https://arty.example.com.evil.test/artybox/",
            "https://arty.example.com@evil.test/artybox/", "http://arty.example.com/artybox/", "https://arty.example.com:8443/artybox/",
            "javascript:alert(1)", "intent://x", "not a url", "",
        )) {
            assertFalse(ArtyBoxLink.staysOnArtyBox(awayPage, target), target)
        }
    }

    @Test
    fun theAccessTokenIsOnlyForTheBrainsOwnHost() {
        assertTrue(ArtyBoxLink.isSameHost(awayPage, "https://arty.example.com/artybox/assets/x.js"))
        assertFalse(ArtyBoxLink.isSameHost(awayPage, "https://cdn.example.com/x.js"))
        assertFalse(ArtyBoxLink.isSameHost(awayPage, "https://arty.example.com@evil.test/"))
    }

    @Test
    fun hostAndSchemeAreComparedIgnoringCase() {
        assertTrue(ArtyBoxLink.isSameHost("https://Arty.Example.com/artybox/", "https://arty.example.com"))
        assertTrue(ArtyBoxLink.isSameHost("HTTPS://arty.example.com/artybox/", "https://ARTY.example.com/x"))
        assertFalse(ArtyBoxLink.isSameHost("https://arty.example.com/artybox/", "http://arty.example.com/"))
    }

    @Test
    fun noOriginForAPortOutsideOneToSixtyFiveThousand() {
        for (port in listOf(0, 65536, 99999)) assertNull(ArtyBoxLink.origin("https://arty.example.com:$port/artybox/"), "$port")
        assertEquals("https://arty.example.com:65535", ArtyBoxLink.origin("https://arty.example.com:65535/artybox/"))
        assertEquals("https://arty.example.com", ArtyBoxLink.origin("HTTPS://Arty.Example.com/artybox/"))
    }

    @Test
    fun logsNameThePathOnly() {
        assertEquals("/artybox/", ArtyBoxLink.logPath("https://arty.example.com/artybox/?native=1#arty=eyJrZXkiOiJzZWNyZXQifQ"))
        assertEquals("/v1/chat/completions", ArtyBoxLink.logPath("http://user:pass@192.0.2.7:8081/v1/chat/completions?key=k"))
        assertEquals("(unreadable address)", ArtyBoxLink.logPath("not a url with secret"))
    }

    @Test
    fun redirectsAndImpossibleStatusesBecomeABadGateway() {
        for (status in listOf(200, 204, 206, 101, 400, 401, 404, 500, 503, 599)) assertEquals(status, ArtyBoxLink.passableStatus(status), "$status")
        for (status in listOf(300, 301, 302, 303, 307, 308, 399, -1, 0, 99, 600, 999)) assertEquals(502, ArtyBoxLink.passableStatus(status), "$status")
    }

    @Test
    fun theReasonPhraseIsNeverBlankOrNonAscii() {
        assertEquals("Not Found", ArtyBoxLink.reasonPhrase("Not Found", 404))
        assertEquals("OK", ArtyBoxLink.reasonPhrase(null, 200))
        assertEquals("OK", ArtyBoxLink.reasonPhrase("  ", 200))
        assertEquals("Error", ArtyBoxLink.reasonPhrase("Ungültig", 400))
        assertEquals("Error", ArtyBoxLink.reasonPhrase("bad\nline", 500))
    }
}
