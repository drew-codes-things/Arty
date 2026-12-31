package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class SeenTextTest {
    private val fourLines = List(4) { LineEdges(it * 20f, (it + 1) * 20f) }

    private fun source(name: String) = File("src/main/kotlin/app/arty/ui/$name").readText()

    private fun functionIn(name: String, function: String) = source(name).substringAfter("fun $function(").substringBefore("\n}\n")

    @Test
    fun `a line counts once all of it was in sight, and every line has to`() {
        val lines = SeenLines { true }
        lines.laidOut(fourLines)
        lines.inSight(0f, 50f)
        assertFalse(lines.isAllSeen)
        lines.inSight(50f, 100f)
        assertFalse(lines.isAllSeen)
        lines.inSight(35f, 65f)
        assertTrue(lines.isAllSeen)
    }

    @Test
    fun `lines laid out anew have to be seen anew, and the same ones do not`() {
        val lines = SeenLines { true }
        lines.laidOut(fourLines)
        lines.inSight(0f, 40f)
        lines.laidOut(fourLines.map { LineEdges(it.top * 2, it.bottom * 2) })
        lines.inSight(80f, 160f)
        assertFalse(lines.isAllSeen)
        lines.laidOut(fourLines.map { LineEdges(it.top * 2, it.bottom * 2) })
        lines.inSight(0f, 80f)
        assertTrue(lines.isAllSeen)
    }

    @Test
    fun `without a known layout there is more to read`() {
        val lines = SeenLines { true }
        lines.inSight(0f, 1_000f)
        assertFalse(lines.isAllSeen)
        val prompt = PromptInSight(hasPreview = true) { true }
        assertTrue(prompt.hasMore)
        listOf(prompt.heading, prompt.preview).forEach {
            it.laidOut(fourLines)
            it.inSight(0f, 80f)
        }
        assertTrue(prompt.box.canScrollForward && prompt.hasMore)
    }

    @Test
    fun `the question counts too, not only what stands in the box`() {
        val prompt = PromptInSight(hasPreview = false) { true }
        prompt.heading.laidOut(fourLines)
        prompt.heading.inSight(20f, 80f)
        assertTrue(prompt.hasMore)
        prompt.heading.inSight(0f, 20f)
        assertFalse(prompt.hasMore)
    }

    @Test
    fun `the sign follows the real layout and stands directly above Allow`() {
        val card = functionIn("ComputersScreen.kt", "PermissionCard")
        assertTrue("onTextLayout = inSight.heading::laidOut, modifier = Modifier.watchedBy(inSight.heading)" in card)
        assertTrue("Preview(prompt.preview, inSight.box, inSight.preview)" in card)
        assertTrue(Regex("""MoreToRead\(inSight\.hasMore\)\s+Row\([^\n]+\s+ArtyButton\(onClick = onAllow""").containsMatchIn(card))
        val preview = functionIn("ComputersScreen.kt", "Preview")
        listOf("onTextLayout = { lines?.laidOut(it) }", ".verticalScroll(scroll)", "Modifier.watchedBy(lines)").forEach { assertTrue(it in preview, it) }
        val sight = source("SeenText.kt")
        assertTrue("text.boundsInWindow()" in sight && "LineEdges(shown.top - top, shown.bottom - top)" in sight)
        assertTrue(".drawBehind { lines.drawnAt?.let { lines.inSight(it.top, it.bottom) } }" in sight)
    }

    @Test
    fun `nothing counts as seen before the list has come to rest`() {
        var isAtRest = false
        val lines = SeenLines { isAtRest }
        lines.laidOut(fourLines)
        lines.inSight(0f, 80f)
        assertFalse(lines.isAllSeen)
        isAtRest = true
        lines.inSight(40f, 80f)
        assertFalse(lines.isAllSeen)
        lines.inSight(0f, 40f)
        assertTrue(lines.isAllSeen)
    }

    @Test
    fun `a line behind a floating button counts only once it was in sight without the button`() {
        val cover = FloatingCover()
        val lines = SeenLines(cover) { true }
        lines.topInWindow = 500f
        lines.laidOut(fourLines)
        cover.top = 550f
        lines.inSight(0f, 80f)
        assertFalse(lines.isAllSeen)
        cover.top = 579f
        lines.inSight(0f, 80f)
        assertTrue(lines.isAllSeen)
    }

    @Test
    fun `without a floating button nothing is taken away, and both parts of a question mind it`() {
        val cover = FloatingCover()
        val prompt = PromptInSight(hasPreview = true, cover) { true }
        cover.top = 40f
        listOf(prompt.heading, prompt.preview).forEach {
            it.laidOut(fourLines)
            it.inSight(0f, 80f)
            assertFalse(it.isAllSeen)
        }
        cover.top = Float.POSITIVE_INFINITY
        listOf(prompt.heading, prompt.preview).forEach {
            it.inSight(0f, 80f)
            assertTrue(it.isAllSeen)
        }
    }

    @Test
    fun `both floating buttons of a session cover what is behind them, and only while they are there`() {
        val session = functionIn("ComputersScreen.kt", "SessionView")
        assertTrue("val atTheFoot = Modifier.align(Alignment.BottomCenter).padding(bottom = 12.dp).covering(cover)" in session)
        assertTrue("JumpToLatest(showJump && !atBottom, atTheFoot, goToTheEnd)" in session && "QuestionAway(isQuestionAway, atTheFoot, goToTheQuestion)" in session)
        assertTrue("onDispose { cover.top = Float.POSITIVE_INFINITY }" in source("SeenText.kt"))
        assertTrue("lines.topInWindow = top" in source("SeenText.kt"))
    }

    @Test
    fun `the end of a question is in sight only when nothing of its last line is cut`() {
        assertTrue(isEndInSight(shownBottom = 700f, end = 700.5f))
        assertFalse(isEndInSight(shownBottom = 700f, end = 720f))
    }

    @Test
    fun `a session is at rest once the jump of its newest news is over`() {
        val session = functionIn("ComputersScreen.kt", "SessionView")
        assertTrue(Regex("""val jump = follow\s+if \(jump == 0\) return@LaunchedEffect\s+val items = snapshotFlow \{ listState\.layoutInfo\.totalItemsCount }\.first \{ it > 0 }""").containsMatchIn(session))
        assertTrue(Regex("""listState\.goToTheEnd\(items\)\s+} finally \{\s+restedAfter = jump\s+}""").containsMatchIn(session))
        assertTrue("isAtRest = { follow > 0 && restedAfter == follow }" in session)
        assertTrue("PromptInSight(hasPreview = prompt.preview.isNotBlank(), cover, isAtRest)" in functionIn("ComputersScreen.kt", "PermissionCard"))
    }
}
