package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class ArtyBoxVoiceTest {
    @Test
    fun theBridgeIsAllowedOnlyOnTheArtyBoxOrigin() {
        assertEquals(setOf("https://arty.example.com"), ArtyBoxVoice.allowedOrigins("https://arty.example.com/artybox/"))
        assertEquals(setOf("http://192.168.1.20:8080"), ArtyBoxVoice.allowedOrigins("http://192.168.1.20:8080/artybox/"))
    }

    @Test
    fun theOriginRuleDropsPathQueryAndDefaultPortsAndLowersTheHost() {
        assertEquals(setOf("https://arty.example.com"), ArtyBoxVoice.allowedOrigins("https://Arty.Example.com:443/artybox/?native=1"))
        assertEquals(setOf("http://arty.local"), ArtyBoxVoice.allowedOrigins("http://arty.local:80/artybox/"))
        assertEquals(setOf("https://arty.example.com:8443"), ArtyBoxVoice.allowedOrigins("https://arty.example.com:8443/artybox/"))
        assertEquals(setOf("http://[::1]:8080"), ArtyBoxVoice.allowedOrigins("http://[::1]:8080/artybox/"))
    }

    @Test
    fun theOriginRuleMatchesWhatIsSameHostAccepts() {
        val page = "http://192.168.1.20:8080/artybox/"
        val rule = ArtyBoxVoice.allowedOrigins(page).single()
        assertEquals(true, ArtyBoxLink.isSameHost(page, rule))
    }

    @Test
    fun noBridgeForAnAddressThatIsNotAPlainWebOrigin() {
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins(""))
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins("not an address"))
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins("ftp://arty.example.com/artybox/"))
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins("file:///sdcard/artybox/"))
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins("https://user:pass@arty.example.com/artybox/"))
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins("*"))
        assertEquals(emptySet(), ArtyBoxVoice.allowedOrigins("//arty.example.com/artybox/"))
    }

    @Test
    fun anAddressWithNoSchemeIsNeverTheSameHost() {
        assertEquals(false, ArtyBoxLink.isSameHost("https://arty.example.com/artybox/", "//arty.example.com/artybox/"))
    }

    @Test
    fun thePageCanOnlyStartAndStop() {
        assertEquals(ArtyBoxVoice.Command.START, ArtyBoxVoice.command("start"))
        assertEquals(ArtyBoxVoice.Command.STOP, ArtyBoxVoice.command("stop"))
    }

    @Test
    fun anyOtherMessageIsIgnored() {
        listOf(null, "", "START", " start", "start ", "stop\n", "cancel", "{\"type\":\"start\"}", "start;stop").forEach {
            assertNull(ArtyBoxVoice.command(it), "expected $it to be ignored")
        }
    }

    @Test
    fun partialAndFinalRepliesCarryTheText() {
        assertReply(ArtyBoxVoice.partial("hello"), "partial", "text", "hello")
        assertReply(ArtyBoxVoice.final("hello there"), "final", "text", "hello there")
    }

    @Test
    fun repliesEscapeQuotesAndNewlines() {
        val tricky = "she said \"hi\"\n</script>\\"
        assertReply(ArtyBoxVoice.final(tricky), "final", "text", tricky)
    }

    @Test
    fun errorsUseTheBrowserSpeechErrorNames() {
        assertReply(ArtyBoxVoice.error(ArtyBoxVoice.Failure.NO_SPEECH), "error", "error", "no-speech")
        assertReply(ArtyBoxVoice.error(ArtyBoxVoice.Failure.NOT_ALLOWED), "error", "error", "not-allowed")
        assertReply(ArtyBoxVoice.error(ArtyBoxVoice.Failure.AUDIO_CAPTURE), "error", "error", "audio-capture")
        assertReply(ArtyBoxVoice.error(ArtyBoxVoice.Failure.NETWORK), "error", "error", "network")
        assertReply(ArtyBoxVoice.error(ArtyBoxVoice.Failure.ABORTED), "error", "error", "aborted")
        assertReply(ArtyBoxVoice.error(ArtyBoxVoice.Failure.UNAVAILABLE), "error", "error", "service-not-allowed")
    }

    private fun assertReply(json: String, type: String, field: String, value: String) {
        val reply = JSONObject(json)
        assertEquals(setOf("type", field), reply.keySet())
        assertEquals(type, reply.getString("type"))
        assertEquals(value, reply.getString(field))
    }
}
