package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

class ThinkingClockTest {
    private val sources = File("src/main/kotlin/app/arty").walk().filter { it.extension == "kt" }.flatMap { it.readLines() }.toList()
    private val timedNames = Regex("thinkingSince|countedFrom|- since\\b")

    @Test
    fun `the seconds of a reply are counted on a clock that a clock change cannot move`() {
        val onTheWallClock = sources.filter { "currentTimeMillis" in it && timedNames.containsMatchIn(it) }
        assertEquals(emptyList(), onTheWallClock)
    }
}
