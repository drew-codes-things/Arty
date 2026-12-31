package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class StepDetailsTest {
    private fun opened(calls: String, kind: String = "code") =
        StepDetails.read(JSONObject("""{"turn_id":"t","id":3,"kind":"$kind","state":"done","sentence":"Ran a command","calls":$calls}"""))

    private val call = """{"sentence":"Ran a command with ls","state":"done",
        "input":{"type":"text/plain","text":"ls -l","cut":false,"lines_left_out":0},
        "output":{"type":"text/plain","text":"exit code 0\na.txt","cut":true,"lines_left_out":212}}"""

    @Test
    fun `a step has a call for each command with what was asked and what came back`() {
        val shown = opened("[$call,$call]") as StepOpened.Shown
        assertEquals(2, shown.calls.size)
        assertEquals(StepCall("Ran a command with ls", StepState.DONE, StepText("ls -l", TextLook.COMMAND),
            StepText("exit code 0\na.txt", TextLook.PLAIN, true, 212)), shown.calls.first())
    }

    @Test
    fun `only a command is coloured as one`() {
        assertEquals(TextLook.PLAIN, (opened("[$call]", kind = "file") as StepOpened.Shown).calls.single().asked?.look)
    }

    @Test
    fun `nothing back yet is told apart from nothing back at all`() {
        fun line(state: String) = (opened("""[{"sentence":"x","state":"$state","input":null,"output":null}]""") as StepOpened.Shown).calls.single()
        assertNull(line("running").asked)
        assertNull(line("running").cameBack)
        assertEquals("Still running", line("running").nothingBackLine)
        assertEquals("Nothing came back", line("failed").nothingBackLine)
    }

    @Test
    fun `an answer with nothing in it reads as no longer kept`() {
        listOf("[]", "null", "[5]", "\"x\"").forEach { assertEquals(StepOpened.NotKept, opened(it), it) }
    }

    @Test
    fun `texts from the brain are read once more on the phone`() {
        val dirty = """[{"sentence":"a\u202eb","state":"done","input":{"text":"\u001b[31mls"},"output":{"text":7}}]"""
        val read = (opened(dirty) as StepOpened.Shown).calls.single()
        assertEquals("a b", read.sentence)
        assertEquals("^[[31mls", read.asked?.text)
        assertNull(read.cameBack)
    }

    @Test
    fun `sentences are read by step id and odd ones are left out`() {
        val read = StepDetails.readSentences(JSONObject("""{"steps":[{"id":3,"sentence":"Looked at the files in Downloads"},{"id":"x","sentence":"No"},{"id":4,"sentence":""},7]}"""))
        assertEquals(mapOf(3L to "Looked at the files in Downloads"), read)
        assertEquals(emptyMap(), StepDetails.readSentences(JSONObject()))
    }

    @Test
    fun `a turn without an id or in a chat the brain can't know has no address`() {
        assertEquals(TurnAddress("c-1", "t"), TurnAddress.of("c-1", "t"))
        assertNull(TurnAddress.of("c-1", null))
        assertNull(TurnAddress.of("c-1", " "))
        assertNull(TurnAddress.of("c 1", "t"))
    }

    @Test
    fun `a step shows sixty calls at most`() {
        assertEquals(60, (opened(List(61) { call }.joinToString(",", "[", "]")) as StepOpened.Shown).calls.size)
    }

    @Test
    fun `what the brain took out is told, and what it did not is not`() {
        fun read(cleaned: String) = (opened("""[{"sentence":"x","state":"done","input":{"text":"ls"$cleaned},"output":{"text":"a"$cleaned}}]""") as StepOpened.Shown).calls.single()
        assertEquals(listOf(PlainOutput.CLEANED_NOTE, PlainOutput.CLEANED_NOTE), read(""","cleaned":true""").let { listOf(it.asked?.hiddenNote, it.cameBack?.hiddenNote) })
        assertEquals(listOf(null, null), read("").let { listOf(it.asked?.hiddenNote, it.cameBack?.hiddenNote) })
    }
}
