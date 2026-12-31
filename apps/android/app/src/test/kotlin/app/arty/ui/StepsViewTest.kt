package app.arty.ui

import androidx.compose.ui.text.AnnotatedString
import app.arty.core.TextLook
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class StepsViewTest {
    private val view = File("src/main/kotlin/app/arty/ui/StepsView.kt").readText()
    private val lively = "[a link](https://sea.example) <b>bold</b> **stars** https://sea.example"

    private fun functionIn(name: String) = view.substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `a step row is never held to a guessed height that could cut off its last line`() {
        assertFalse("IntrinsicSize" in view)
    }

    @Test
    fun `no link and no markup in a step comes alive`() {
        TextLook.entries.forEach { look ->
            val shown = coloured(lively, look)
            assertEquals(lively, shown.text.removePrefix("$ "))
            assertEquals(emptyList<AnnotatedString.Range<*>>(), shown.getLinkAnnotations(0, shown.length))
            assertTrue(shown.spanStyles.all { it.item.fontWeight == null && it.item.textDecoration == null })
        }
        assertFalse("MarkdownText" in view)
    }

    @Test
    fun `a command and a change keep every sign and get colours`() {
        assertEquals("$ ls -l | grep 'a b'", coloured("ls -l | grep 'a b'", TextLook.COMMAND).text)
        val change = coloured("path: a\n- old\n+ new", TextLook.CHANGES)
        assertEquals("path: a\n- old\n+ new", change.text)
        assertEquals(listOf("- old" to ArtyColors.Caution, "+ new" to ArtyColors.Added),
            change.spanStyles.map { change.text.substring(it.start, it.end) to it.item.color })
    }

    @Test
    fun `the sign stands still when less motion is asked for`() {
        val place = functionIn("MovingSign").lines().first { "val place" in it }
        assertTrue("if (LocalReducedMotion.current) remember { mutableFloatStateOf(0f) } else movingPlace()" in place)
        assertEquals(1, Regex("rememberInfiniteTransition\\(").findAll(view).count())
    }

    @Test
    fun `everything that can be tapped is as high as a finger needs`() {
        assertTrue("private val TOUCH_HEIGHT = 48.dp" in view)
        val tappable = Regex("\\.clickable\\(|ArtyTextButton\\(").findAll(view).count()
        assertEquals(tappable, Regex("heightIn\\(min = TOUCH_HEIGHT\\)").findAll(view).count())
    }

    @Test
    fun `a line and a step stay open by their own name`() {
        val unfolded = Unfolded()
        unfolded.turn("turn")
        unfolded.turn("turn/step-1")
        assertTrue("turn" in unfolded && "turn/step-1" in unfolded && "turn/step-2" !in unfolded)
        unfolded.turn("turn")
        assertTrue("turn" !in unfolded && "turn/step-1" in unfolded)
    }
}
