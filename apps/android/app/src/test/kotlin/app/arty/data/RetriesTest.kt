package app.arty.data

import kotlin.test.Test
import kotlin.test.assertEquals

class RetriesTest {
    @Test
    fun `retrying after a failed reply drops it and asks again under a new turn id`() {
        val asked = StoredMessage("user", "hello", 1L, turnId = "old")
        val failed = StoredMessage("assistant", "Arty hit an error", 2L, failed = true)
        val retried = Retries.afterFailedReply(listOf(StoredMessage("user", "earlier", 0L, turnId = "first"), StoredMessage("assistant", "hi", 0L), asked, failed), "new")
        assertEquals(listOf("first", null, "new"), retried.map { it.turnId })
        assertEquals(3, retried.size)
    }
}
