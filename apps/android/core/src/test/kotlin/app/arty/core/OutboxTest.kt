package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class OutboxTest {
    private fun failure(status: Int, neverSent: Boolean = false) = ArtyException(status, "failed", neverSent = neverSent)

    @Test
    fun `only a change that may have reached the brain may have arrived`() {
        assertFalse(Outbox.mayHaveArrived(failure(0, neverSent = true)))
        for (status in listOf(0, 502, 504, 520, 524)) assertTrue(Outbox.mayHaveArrived(failure(status)), "status $status")
        for (status in listOf(409, 500, 503)) assertFalse(Outbox.mayHaveArrived(failure(status)), "status $status")
    }

    @Test
    fun `the wait before each retry grows and then stops growing`() {
        assertEquals(listOf(2_000L, 5_000L, 15_000L, 30_000L, 60_000L, 60_000L, 60_000L), listOf(1, 2, 3, 4, 5, 6, 40).map(Outbox::backoffMs))
        assertEquals(0L, Outbox.backoffMs(0))
    }

    @Test
    fun `a request that never left the phone or that the proxy refused waits to send`() {
        assertEquals(Delivery.WAITING, Outbox.classifyFailure(failure(0, neverSent = true), 0L))
        for (status in listOf(429, 503, 521, 522, 523, 525, 526, 530)) assertEquals(Delivery.WAITING, Outbox.classifyFailure(failure(status), 9 * 3_600_000L), "status $status")
    }

    @Test
    fun `a connection that failed once the request may have been written may not have sent`() {
        assertEquals(Delivery.UNSURE, Outbox.classifyFailure(failure(0), 0L))
    }

    @Test
    fun `a request cut off by Cloudflare after it was sent may not have sent`() {
        assertEquals(Delivery.UNSURE, Outbox.classifyFailure(failure(524), 0L))
    }

    @Test
    fun `a refusal from the brain is a real error and not an outbox case`() {
        for (status in listOf(400, 401, 403, 404, 413, 500)) assertNull(Outbox.classifyFailure(failure(status), 0L), "status $status")
    }

    @Test
    fun `a message that may not go later is shown as unsent instead of waiting, a real error stays one`() {
        for (error in listOf(failure(0, neverSent = true), failure(429), failure(503), failure(502), failure(0))) {
            assertEquals(Delivery.UNSURE, Outbox.classifyFailure(error, 0L, mayGoLater = false), "status ${error.status}")
            assertEquals(Outbox.classifyFailure(error, 0L), Outbox.classifyFailure(error, 0L, mayGoLater = true), "status ${error.status}")
        }
        assertNull(Outbox.classifyFailure(failure(403), 0L, mayGoLater = false))
        assertFalse(Outbox.isDue(Outbox.afterFailure(null, Delivery.UNSURE, now = 0L), now = Long.MAX_VALUE))
    }

    @Test
    fun `a retry after the brain's one hour memory shows a short warning`() {
        assertNull(Outbox.retryWarning(sentAtMs = 0L, nowMs = 3_600_000L))
        assertEquals(Outbox.STALE_NOTE, Outbox.retryWarning(sentAtMs = 0L, nowMs = 3_600_001L))
        assertTrue(Outbox.RETRY_NOTE.contains("twice"))
    }

    @Test
    fun `a failed send is queued with its next try time and counts its tries`() {
        val first = Outbox.afterFailure(Outbox.sending(), Delivery.WAITING, now = 1_000L)
        assertEquals(Handover(Delivery.WAITING, 1, 3_000L), first)
        assertEquals(Handover(Delivery.WAITING, 2, 10_000L), Outbox.afterFailure(first, Delivery.WAITING, now = 5_000L))
    }

    @Test
    fun `a waiting message is due once its time has come`() {
        val waiting = Outbox.afterFailure(null, Delivery.WAITING, now = 1_000L)
        assertFalse(Outbox.isDue(waiting, 2_999L))
        assertTrue(Outbox.isDue(waiting, 3_000L))
    }

    @Test
    fun `a message that may not have sent is never due however long it waits`() {
        val unsure = Outbox.afterFailure(Handover(Delivery.WAITING, 3, 0L), Delivery.UNSURE, now = 0L)
        assertEquals(Delivery.UNSURE, unsure.delivery)
        assertFalse(Outbox.isDue(unsure, Long.MAX_VALUE))
        assertFalse(Outbox.isDue(Outbox.sending(), Long.MAX_VALUE))
    }

    @Test
    fun `a message caught mid-send by a restart comes back as one that may not have sent`() {
        assertEquals(Delivery.UNSURE, Outbox.afterRestart(Outbox.sending()).delivery)
        val waiting = Handover(Delivery.WAITING, 2, 9_000L)
        assertEquals(waiting, Outbox.afterRestart(waiting))
    }

    @Test
    fun `only the three lost answer notices count as a reply that never came`() {
        for (text in listOf(ChatWait.RESTARTED, ChatWait.EXPIRED, ChatWait.GAVE_UP)) assertTrue(Outbox.replyNeverCame(text))
        assertFalse(Outbox.replyNeverCame("Arty hit an error: the engine is down"))
    }

    @Test
    fun `a held message blocks a new send and the labels are short and plain`() {
        assertNull(Outbox.blockReason(null))
        assertTrue(Outbox.blockReason(Delivery.WAITING)!!.contains("waiting", ignoreCase = true))
        assertTrue(Outbox.blockReason(Delivery.SENDING)!!.contains("waiting", ignoreCase = true))
        assertTrue(Outbox.blockReason(Delivery.UNSURE)!!.contains("may not have sent", ignoreCase = true))
        assertEquals("Waiting to send", Outbox.label(Delivery.WAITING))
        assertEquals("May not have sent", Outbox.label(Delivery.UNSURE))
        assertEquals("", Outbox.label(Delivery.SENDING))
        assertEquals("", Outbox.label(null))
    }

    @Test
    fun `a refusal that can come after the brain took the request retries only while the key is surely held`() {
        val fifty = Outbox.AUTO_RETRY_LIMIT_MS
        for (status in listOf(502, 504, 520, 527)) {
            assertEquals(Delivery.WAITING, Outbox.classifyFailure(failure(status), fifty - 1), "status $status")
            assertEquals(Delivery.UNSURE, Outbox.classifyFailure(failure(status), fifty), "status $status")
            assertTrue(Outbox.refusalMayHaveBeenTaken(failure(status)))
        }
        assertFalse(Outbox.refusalMayHaveBeenTaken(failure(503)))
    }

    @Test
    fun `a message that waited on such a refusal stops auto retrying at 50 minutes`() {
        val risky = Outbox.afterFailure(null, Delivery.WAITING, now = 2_000L, mayBeTaken = true)
        assertEquals(risky, Outbox.expireIfStale(risky, 1_000L, 1_000L + Outbox.AUTO_RETRY_LIMIT_MS - 1))
        assertEquals(Delivery.UNSURE, Outbox.expireIfStale(risky, 1_000L, 1_000L + Outbox.AUTO_RETRY_LIMIT_MS).delivery)
        assertEquals(1_000L + Outbox.AUTO_RETRY_LIMIT_MS, Outbox.staleAt(risky, 1_000L))
        val safe = Outbox.afterFailure(null, Delivery.WAITING, now = 2_000L)
        assertEquals(safe, Outbox.expireIfStale(safe, 1_000L, 1_000L + 5 * Outbox.AUTO_RETRY_LIMIT_MS))
        assertNull(Outbox.staleAt(safe, 1_000L))
    }
}
