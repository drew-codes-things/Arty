package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class WorkingLineLayoutTest {
    private fun source(name: String) = File("src/main/kotlin/app/arty/ui/$name").readText()
    private fun functionIn(source: String, name: String) = source.substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `a long label is cut while the seconds and the arrow stay`() {
        val line = functionIn(source("StepsView.kt"), "StepsLine")
        assertTrue("maxLines = 1, overflow = TextOverflow.Ellipsis" in line)
        assertEquals(1, Regex("weight\\(").findAll(line).count())
        assertTrue(line.indexOf("weight(") < line.indexOf("seconds()") && line.indexOf("seconds()") < line.indexOf("Arrow(isOpen)"))
    }

    @Test
    fun `a new step is told politely and the seconds never`() {
        val line = functionIn(source("StepsView.kt"), "WorkingStepsLine")
        assertTrue("liveRegion = LiveRegionMode.Polite" in line)
        assertTrue("clearAndSetSemantics {}" in line.substringAfter("elapsedSeconds(start)"))
    }

    @Test
    fun `the line starts with the step going on, follows each new list and looks again after the hold`() {
        val words = functionIn(source("ChatScreen.kt"), "workingLabel")
        assertTrue("mutableStateOf(ReplySteps.openingLine(steps, SystemClock.elapsedRealtime()))" in words)
        val followed = words.substringAfter("LaunchedEffect(steps) {", "")
        val again = "line = ReplySteps.nextLine(line, steps, SystemClock.elapsedRealtime())"
        assertEquals(2, followed.split(again).size - 1)
        assertTrue(followed.indexOf(again) < followed.indexOf("delay(ReplySteps.staysFor(") && followed.indexOf("delay(") < followed.lastIndexOf(again))
    }

    @Test
    fun `a running reply shows the step in one place, whether or not its answer has begun`() {
        val turn = functionIn(source("ChatScreen.kt"), "ArtyTurn")
        assertEquals(1, Regex("WorkingStepsLine\\(workingLabel\\(").findAll(turn).count())
        assertTrue(turn.indexOf("WorkingStepsLine(") < turn.indexOf("vm.partialReply?.let"))
    }
}
