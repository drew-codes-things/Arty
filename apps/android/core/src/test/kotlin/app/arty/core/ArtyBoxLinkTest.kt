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
    private val turn = "3f2b8c1e-9a4d-4e6f-b1c2-0d9e8f7a6b5c"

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
            "http://192.0.2.7:8081/artybox/avatar.vrm", "http://192.0.2.7:8081/v1/artybox/character/x", "http://192.0.2.7:8081/v1/artybox/outfits",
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
    fun theKeyGoesToAPostThatSpeaksASentenceOrStopsATurnAndNothingElse() {
        val key = mapOf("Authorization" to "Bearer k-123")
        for (target in listOf("http://192.0.2.7:8081/v1/speech", "http://192.0.2.7:8081/v1/chat/turns/$turn/stop")) {
            assertEquals(key, ArtyBoxLink.headersFor(home, homePage, target, "POST"), target)
            for (method in listOf("GET", "PUT", "DELETE", "OPTIONS", "post")) {
                assertTrue(ArtyBoxLink.headersFor(home, homePage, target, method).isEmpty(), "$method $target")
            }
            assertTrue(ArtyBoxLink.headersFor(home, homePage, target).isEmpty(), target)
        }
    }

    @Test
    fun lookAlikesOfTheSpeechAndTurnStopPathsGetNoKey() {
        val base = "http://192.0.2.7:8081"
        val stop = "/v1/chat/turns/$turn/stop"
        val paths = listOf(
            "/v1/speech/", "/v1/speech/x", "/v1/speechx", "/v1//speech", "/v1/speech?x=1", "/v1/speech?", "/v1/speech#x",
            "/v1%2Fspeech", "/v1/%73peech", "/V1/speech", "/artybox/v1/speech", "/artybox/../v1/speech", "$stop/", "$stop/x",
            "$stop?x=1", "$stop?", "$stop#x", "${stop}ped", "/v1/chat/turns/$turn", "/v1/chat/turns/$turn/trace",
            "/v1/chat/turns/${turn.uppercase()}/stop", "/v1/chat/turns/${turn}0/stop", "/v1/chat/turns/${turn.drop(1)}/stop",
            "/v1/chat/turns//stop", "/v1/chat/turns/abc/stop", "/v1/chat/turns/$turn%2Fstop", "/v1/chat/turns/x/$turn/stop",
            "/v1/chat/turns/$turn.json/stop", "/v1/chat/turns/../stop", "/v1/chat/turns/$turn/../../../memory",
            "/v1/chat/turns/$turn%00/stop",
        )
        val elsewhere = listOf(
            "http://192.0.2.7:9999$stop", "https://192.0.2.7:8081$stop", "http://192.0.2.7.evil.test:8081$stop",
            "http://u:p@192.0.2.7:8081$stop", "http://192.0.2.7:9999/v1/speech", "http://evil.test/v1/speech",
        )
        for (target in paths.map { base + it } + elsewhere) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, target, "POST").isEmpty(), target)
        }
    }

    @Test
    fun theKeyGoesToAGetOfTheJobListAndToNothingNearIt() {
        val base = "http://192.0.2.7:8081"
        val jobs = "$base/v1/artybox/jobs"
        assertEquals(mapOf("Authorization" to "Bearer k-123"), ArtyBoxLink.headersFor(home, homePage, jobs, "GET"))
        for (method in listOf("POST", "PUT", "DELETE", "OPTIONS", "HEAD", "get")) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, jobs, method).isEmpty(), method)
        }
        for (other in listOf(
            "$jobs/", "$jobs/x", "${jobs}x", "$jobs?x=1", "$jobs?", "$jobs#x", "$jobs%2Fx", "$base/v1/artybox//jobs",
            "$base/V1/artybox/jobs", "$base/v1/artybox%2Fjobs", "$base/v1/artybox/%6Aobs", "$base/v1/artybox/x/../jobs", "$base/v1/artybox/job",
            "$base/v1/jobs", "$base/v1/tasks", "$base/v1/chat/jobs", "$base/artybox/v1/artybox/jobs",
            "http://192.0.2.7:9999/v1/artybox/jobs", "https://192.0.2.7:8081/v1/artybox/jobs", "http://192.0.2.7.evil.test:8081/v1/artybox/jobs",
            "http://u:p@192.0.2.7:8081/v1/artybox/jobs", "http://evil.test/v1/artybox/jobs",
        )) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, other, "GET").isEmpty(), other)
        }
    }

    @Test
    fun theKeyGoesToTheMemoryPanelRoutesEachWithItsOwnMethodsAndToNothingNearThem() {
        val memory = "http://192.0.2.7:8081/v1/artybox/memory"
        val fact = "$memory/facts/" + "0123456789abcdef".repeat(2)
        val allowed = mapOf(
            memory to listOf("GET"), "$memory/facts" to listOf("GET"), fact to listOf("PATCH", "DELETE"), "$memory/undo" to listOf("POST"),
        )
        for ((url, methods) in allowed) {
            for (method in listOf("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD", "patch", "delete")) {
                val expected = if (method in methods) mapOf("Authorization" to "Bearer k-123") else emptyMap()
                assertEquals(expected, ArtyBoxLink.headersFor(home, homePage, url, method), "$method $url")
            }
            val near = listOf(
                "$url/", "$url/x", "${url}x", "$url?via=web", "$url?", "$url#x", "$url%2Fx", url.replace("/artybox/", "/artybox//"),
                url.replace("/v1/", "/V1/"), url.replace("memory", "%6Demory"), url.replace(":8081", ":9999"), url.replace("http:", "https:"),
                url.replace("192.0.2.7", "192.0.2.7.evil.test"), url.replace("//", "//u:p@"), url.replace("/artybox/", "/"),
            )
            for (other in near) for (method in methods) {
                assertTrue(ArtyBoxLink.headersFor(home, homePage, other, method).isEmpty(), "$method $other")
            }
        }
        for (id in listOf("fact_1", "0".repeat(31), "0".repeat(33), "A".repeat(32), "0".repeat(32) + "%00", "..")) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, "$memory/facts/$id", "DELETE").isEmpty(), id)
        }
    }

    @Test
    fun theKeyGoesToAGetOfTheAddOnListAndOfAnAddOnIdFromItAndToNothingNearThem() {
        val list = "http://192.0.2.7:8081/v1/artybox/addons"
        for (url in listOf(list, "$list/0123456789abcdef")) {
            for (method in listOf("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD", "get")) {
                val expected = if (method == "GET") mapOf("Authorization" to "Bearer k-123") else emptyMap()
                assertEquals(expected, ArtyBoxLink.headersFor(home, homePage, url, method), "$method $url")
            }
            for (other in listOf(
                "$url/", "$url/x", "${url}x", "$url?x=1", "$url?", "$url#x", "$url%2Fx", url.replace("/artybox/", "/artybox//"),
                url.replace("/v1/", "/V1/"), url.replace("addons", "%61ddons"), url.replace(":8081", ":9999"), url.replace("http:", "https:"),
                url.replace("192.0.2.7", "192.0.2.7.evil.test"), url.replace("//", "//u:p@"), url.replace("/artybox/", "/"),
                url.replace("/v1/", "/artybox/v1/"),
            )) {
                assertTrue(ArtyBoxLink.headersFor(home, homePage, other, "GET").isEmpty(), other)
            }
        }
        for (id in listOf("Red-Hat.glb", "0".repeat(15), "0".repeat(17), "A".repeat(16), "0".repeat(16) + "%00", "..", "%2e%2e")) {
            assertTrue(ArtyBoxLink.headersFor(home, homePage, "$list/$id", "GET").isEmpty(), id)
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
