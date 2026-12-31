package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ComposerNumbersTest {
    private val widths = listOf(100, 50, 60, 80, 40)

    @Test
    fun `numbers stay on one line where there is room for all of them`() {
        val spots = ComposerNumbers.place(widths, gap = 10, room = 370)
        assertEquals(listOf(0, 110, 170, 240, 330), spots.map { it.x })
        assertEquals(1, ComposerNumbers.lineCount(spots))
    }

    @Test
    fun `numbers that do not fit go on to the next line whole`() {
        val spots = ComposerNumbers.place(widths, gap = 10, room = 369)
        assertEquals(listOf(0, 0, 0, 0, 1), spots.map { it.line })
        assertEquals(0, spots.last().x)
    }

    @Test
    fun `no number is left out or runs past the edge however narrow the line`() {
        val spots = ComposerNumbers.place(widths, gap = 10, room = 120)
        assertEquals(widths.size, spots.size)
        assertTrue(spots.zip(widths).all { (spot, width) -> spot.x + width <= 120 })
        assertEquals(4, ComposerNumbers.lineCount(spots))
    }

    @Test
    fun `a part wider than the line stands alone and no numbers take no lines`() {
        assertEquals(listOf(0 to 0, 0 to 1), ComposerNumbers.place(listOf(200, 20), gap = 10, room = 100).map { it.x to it.line })
        assertEquals(0, ComposerNumbers.lineCount(ComposerNumbers.place(emptyList(), gap = 10, room = 100)))
    }

    @Test
    fun `each number is a part of its own`() {
        val stats = ChatStats(turns = 1, steps = 2, tokensPerSecond = 27.4, tokens = 11_260, cacheHit = 91, contextUsed = 45)
        assertEquals(listOf("1 turn 2 steps", "27 tok/s", "11.3K tok", "Cache hit 91%"), ComposerNumbers.parts(stats))
    }

    @Test
    fun `large text keeps one spare line at most, never a big gap`() {
        assertEquals(2, ComposerNumbers.keptLines(used = 1, widest = 4))
        assertEquals(1, ComposerNumbers.keptLines(used = 0, widest = 5))
        assertEquals(2, ComposerNumbers.keptLines(used = 1, widest = 2))
        assertEquals(3, ComposerNumbers.keptLines(used = 3, widest = 2))
    }

    @Test
    fun `room is kept for the longest numbers a chat is likely to show`() {
        val longest = ComposerNumbers.parts(ComposerNumbers.WIDEST)
        val usual = ComposerNumbers.parts(ChatStats(turns = 42, steps = 317, tokensPerSecond = 120.0, tokens = 98_700, cacheHit = 99))
        assertTrue(longest.zip(usual).all { (kept, shown) -> kept.length >= shown.length })
    }
}
