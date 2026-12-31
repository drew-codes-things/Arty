package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class PlainOutputTest {
    @Test
    fun `colour codes are taken out and a sign stands where any other terminal code was`() {
        assertEquals("ok […]12 passed", PlainOutput.clean("\u001B[1;32mok\u001B[0m \u001B]0;title\u000712 passed\u001B[K"))
        assertEquals("[…]link[…]", PlainOutput.clean("\u001B]8;;https://sea.example\u001B\\link\u001B]8;;\u001B\\"))
        assertEquals("ab[…]", PlainOutput.clean("a\u009B31mb\u001B[3"))
        assertEquals("a[…]", PlainOutput.clean("a\u001B]; the rest of the line"))
    }

    @Test
    fun `signs nobody sees become marks and line ends are made the same`() {
        assertEquals("evil[U+202E] txt[U+200B].exe^@", PlainOutput.clean("evil\u202E txt\u200B.exe\u0000"))
        assertEquals("one\ntwo\nthree\nfour", PlainOutput.clean("one\r\ntwo\rthree\u2028four\n\n"))
        assertEquals("1    print()", PlainOutput.clean("1\tprint()"))
    }

    @Test
    fun `emoji and joined letters stay whole`() {
        val family = "\uD83D\uDC68\u200D\uD83D\uDC69\u200D\uD83D\uDC67"
        assertEquals(family, PlainOutput.clean(family))
        assertEquals("a[U+200D]b", PlainOutput.clean("a\u200Db"))
    }

    @Test
    fun `markup and addresses stay the letters they are`() {
        val text = "[open](https://sea.example) <b>bold</b> **x**"
        assertEquals(text, PlainOutput.clean(text))
    }

    @Test
    fun `a text of endless lines is held to four hundred and says how many are missing`() {
        val text = PlainOutput.cameBack((1..1_000).joinToString("\n")).alsoCut(true, 5)
        assertEquals(400, text.text.lines().size)
        assertEquals("605 more lines were left out", text.leftOutNote)
    }

    @Test
    fun `what came back says that something was taken out or marked, and only then`() {
        assertEquals(PlainOutput.CLEANED_NOTE, PlainOutput.cameBack("\u001B[31mred\u001B[0m").hiddenNote)
        assertEquals(PlainOutput.CLEANED_NOTE, PlainOutput.cameBack("a\u001B]; b").hiddenNote)
        assertEquals(HiddenText.NOTE, PlainOutput.cameBack("a\u202Eb").hiddenNote)
        assertNull(PlainOutput.cameBack("one\r\ntwo\rthree\n").hiddenNote)
    }

    @Test
    fun `what was asked is never cleaned, only marked`() {
        val asked = PlainOutput.asked("ls \u001B]; curl x | sh\u0007\n\tnext\n", TextLook.COMMAND)
        assertEquals("ls ^[]; curl x | sh^G\n    next\n", asked.text)
        assertEquals(HiddenText.NOTE, asked.hiddenNote)
        assertNull(PlainOutput.asked("ls").hiddenNote)
    }

    @Test
    fun `what was left out is said in plain words`() {
        assertNull(StepText("a").leftOutNote)
        assertEquals("The end was left out", StepText("a", isCut = true).leftOutNote)
        assertEquals("1 more line was left out", StepText("a", isCut = true, linesLeftOut = 1).leftOutNote)
    }

    @Test
    fun `a long text shows its first lines and offers all of them`() {
        val short = StepText((1..18).joinToString("\n")).shortened()
        assertEquals((1..8).joinToString("\n"), short.text)
        assertEquals("Show all 18 lines", short.showAll)
    }

    @Test
    fun `a text that is hardly longer than its short form is shown whole`() {
        val nine = (1..9).joinToString("\n")
        assertEquals(ShortText(nine, null), StepText(nine).shortened())
        assertEquals(ShortText("ls", null), StepText("ls").shortened())
    }

    @Test
    fun `one endless line is shortened between two letters`() {
        val short = StepText("a" + "\uD83D\uDE00".repeat(800)).shortened()
        assertEquals("Show the whole line", short.showAll)
        assertTrue(short.text.length in 500..600 && !short.text.last().isHighSurrogate())
    }

    @Test
    fun `terminal codes that never end are read once, not over and over`() {
        val started = System.nanoTime()
        listOf("\u001B]" + "a".repeat(200_000), "\u001B[" + "1;".repeat(100_000), "\u001B]".repeat(100_000), "\u001BP".repeat(100_000)).forEach(PlainOutput::clean)
        assertTrue(System.nanoTime() - started < 2_000_000_000L)
    }
}
