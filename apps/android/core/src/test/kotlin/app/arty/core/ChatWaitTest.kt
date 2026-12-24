package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ChatWaitTest {
    @Test
    fun `brief outages keep the wait going`() {
        for (status in listOf(0, 502, 503, 504)) assertNull(ChatWait.failure(ArtyException(status, "blip")))
    }

    @Test
    fun `cloudflare tunnel answers, a busy brain and a passing server error keep the wait going`() {
        for (status in listOf(429, 500) + (520..530)) assertNull(ChatWait.failure(ArtyException(status, "blip")), "$status")
    }

    @Test
    fun `a forgotten job and a cleared job say different things`() {
        assertEquals(ChatWait.RESTARTED, ChatWait.failure(ArtyException(404, "no such chat job")))
        assertEquals(ChatWait.EXPIRED, ChatWait.failure(ArtyException(410, "expired")))
        assertNotEquals(ChatWait.RESTARTED, ChatWait.EXPIRED)
    }

    @Test
    fun `refused keys and server errors stop the wait with the real problem`() {
        assertEquals("invalid API key", ChatWait.failure(ArtyException(401, "invalid API key")))
        assertEquals("Cloudflare refused", ChatWait.failure(ArtyException(403, "Cloudflare refused")))
        assertEquals("bad request", ChatWait.failure(ArtyException(400, "bad request")))
        assertEquals("not yours", ChatWait.failure(ArtyException(ArtyClient.IDENTITY_NOT_PROVEN, "not yours")))
    }

    @Test
    fun `a server that is not Arty or a lapsed access page keeps the answer waiting and names the reason`() {
        assertEquals("not yours", ChatWait.awayReason(ArtyException(ArtyClient.IDENTITY_NOT_PROVEN, "not yours")))
        assertEquals("lapsed", ChatWait.awayReason(ArtyException(403, "lapsed", accessLapsed = true)))
        assertEquals("sent elsewhere", ChatWait.awayReason(ArtyException(302, "sent elsewhere")))
        for (status in listOf(0, 400, 401, 403, 404, 410, 502)) assertNull(ChatWait.awayReason(ArtyException(status, "other")), "$status")
    }

    @Test
    fun `time at another server does not use up the wait, until Arty no longer has the answer`() {
        val minute = 60_000L
        val wait = AnswerWait(startedMs = 0, giveUpMs = 20 * minute)
        assertFalse(wait.isOver(19 * minute))
        assertTrue(wait.isOver(20 * minute))
        wait.wasAway(30 * minute)
        assertFalse(wait.isOver(49 * minute))
        assertTrue(wait.isOver(50 * minute))
        wait.wasAway(30 * minute)
        assertFalse(wait.isOver(59 * minute))
        assertTrue(wait.isOver(60 * minute))
    }
}
