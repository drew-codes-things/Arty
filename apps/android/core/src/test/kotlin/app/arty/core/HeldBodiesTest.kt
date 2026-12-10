package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class HeldBodiesTest {
    private var now = 0L
    private val held = HeldBodies(clockMs = { now })

    @Test
    fun aBodyIsTakenOnceByItsId() {
        val id = held.hold("{\"a\":1}")
        assertTrue(id.isNotEmpty())
        assertEquals("{\"a\":1}", held.take(id))
        assertNull(held.take(id))
    }

    @Test
    fun idsAreUnguessableAndDistinct() {
        val first = held.hold("x")
        val second = held.hold("x")
        assertNotEquals(first, second)
        assertTrue(first.length >= 32)
    }

    @Test
    fun unknownOrMissingIdsGiveNothing() {
        assertNull(held.take(null))
        assertNull(held.take(""))
        assertNull(held.take("made-up"))
    }

    @Test
    fun anOversizedBodyIsRefused() {
        assertEquals("", held.hold("x".repeat(HeldBodies.MAX_BODY_CHARS + 1)))
    }

    @Test
    fun oldBodiesExpireAndOnlyTheNewestAreKept() {
        val stale = held.hold("old")
        now += HeldBodies.LIFETIME_MS + 1
        assertNull(held.take(stale))
        val ids = (0..HeldBodies.MAX_HELD).map { held.hold("b$it") }
        assertNull(held.take(ids.first()))
        assertEquals("b${HeldBodies.MAX_HELD}", held.take(ids.last()))
    }
}
