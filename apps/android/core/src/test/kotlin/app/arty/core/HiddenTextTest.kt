package app.arty.core

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.json.JSONArray

data class HiddenCase(val name: String, val text: String, val marked: String, val isHidden: Boolean)

object HiddenCases {
    val all = JSONArray(File("../../ios/tests/fixtures/hidden-text.json").readText()).let { read ->
        (0 until read.length()).map { read.getJSONObject(it) }
            .map { HiddenCase(it.getString("name"), it.getString("text"), it.getString("marked"), it.getBoolean("hidden")) }
    }
}

class HiddenTextTest {
    @Test
    fun `every hidden sign becomes a mark and all other letters stay`() {
        assertTrue(HiddenCases.all.size > 15)
        HiddenCases.all.forEach { assertEquals(it.marked, HiddenText.marked(it.text), it.name) }
    }

    @Test
    fun `a text says whether it holds hidden signs`() {
        HiddenCases.all.forEach { assertEquals(it.isHidden, HiddenText.isIn(it.text), it.name) }
    }

    @Test
    fun `a marked text holds nothing hidden and is not marked twice`() {
        HiddenCases.all.map { HiddenText.marked(it.text) }.forEach {
            assertEquals(it, HiddenText.marked(it))
            assertTrue(!HiddenText.isIn(it))
        }
    }

    @Test
    fun `half a letter is marked`() {
        assertEquals("a[U+D83D]b", HiddenText.marked("a\uD83Db"))
    }

    @Test
    fun `the end of a very long text is kept and read in one go`() {
        val started = System.nanoTime()
        val shown = HiddenText.marked("\u001B]" + "a".repeat(500_000) + "\u001B[; rm -rf ~")
        assertTrue(shown.endsWith("a^[[; rm -rf ~"))
        assertEquals(500_000 + "^[]^[[; rm -rf ~".length, shown.length)
        assertTrue(System.nanoTime() - started < 2_000_000_000L)
    }

    @Test
    fun `the line about hidden signs comes only when one of the texts has them`() {
        assertNull(HiddenText.noteFor("ls", "one\r\ntwo"))
        assertEquals(HiddenText.NOTE, HiddenText.noteFor("ls", "a\u202Eb"))
    }
}
