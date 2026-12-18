package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals

class MemoryTextTest {
    @Test
    fun `versions read as who made them and what changed`() {
        assertEquals("#4 Edited as text: 1 added, 2 removed, 9 facts", MemoryText.summary(MemoryVersion(4, 0.0, "text", 1, 2, 9, null)))
        assertEquals("#5 Rolled back to #2: 0 added, 1 removed, 8 facts", MemoryText.summary(MemoryVersion(5, 0.0, "rollback", 0, 1, 8, 2)))
        assertEquals("#1 As Arty found it: 3 added, 0 removed, 3 facts", MemoryText.summary(MemoryVersion(1, 0.0, "found", 3, 0, 3, null)))
        assertEquals("#6 Changed: 0 added, 0 removed, 0 facts", MemoryText.summary(MemoryVersion(6, 0.0, "someday", 0, 0, 0, null)))
    }

    @Test
    fun `removing many facts sends the text that was counted, or asks again when it changed`() {
        assertEquals(MemoryTextResend("## Robin\n", confirmed = true), MemoryText.confirmedSave("## Robin\n", "## Robin\n"))
        assertEquals(MemoryTextResend("", confirmed = false), MemoryText.confirmedSave("## Robin\n", ""))
    }

    @Test
    fun `a save that only changed how sure Arty is says so`() {
        val doc = MemoryTextDoc("", "v1")
        assertEquals("Updated how sure Arty is about 1 fact.", MemoryText.outcome(MemoryTextSave.Saved(doc, false, 0, 0, null, null, 1)))
        assertEquals("Saved as #9: 1 added, 0 removed. Updated how sure Arty is about 2 facts.",
            MemoryText.outcome(MemoryTextSave.Saved(doc, true, 1, 0, 9, null, 2)))
        assertEquals(1, MemoryText.saved(JSONObject("""{"text": "", "version": "v1", "evidence_changed": 1}""")).evidenceChanged)
    }

    @Test
    fun `a save says what changed and passes on any warning`() {
        val doc = MemoryTextDoc("", "v1")
        assertEquals("No changes to save.", MemoryText.outcome(MemoryTextSave.Saved(doc, false, 0, 0, null, null)))
        assertEquals("No changes to save. Facts you asked Arty to forget were left out of the rollback.", MemoryText.outcome(MemoryTextSave.Saved(doc, false, 0, 0, null, "Facts you asked Arty to forget were left out of the rollback.")))
        assertEquals("Saved as #7: 2 added, 1 removed.", MemoryText.outcome(MemoryTextSave.Saved(doc, true, 2, 1, 7, null)))
        assertEquals("Saved as #8: 0 added, 1 removed. Not fully forgotten.", MemoryText.outcome(MemoryTextSave.Saved(doc, true, 0, 1, 8, "Not fully forgotten.")))
        assertEquals("Arty's memory changed.", MemoryText.outcome(MemoryTextSave.Stale("Arty's memory changed.", doc)))
        assertEquals("Remove 3 facts? You can roll this back from History.", MemoryText.outcome(MemoryTextSave.ConfirmLargeDelete(3)))
        assertEquals("Remove 1 fact? You can roll this back from History.", MemoryText.outcome(MemoryTextSave.ConfirmLargeDelete(1)))
        assertEquals("Line 3: can't be read\nLine 9: is too long",
            MemoryText.outcome(MemoryTextSave.Refused("Line 3", listOf(MemoryLineProblem(3, "can't be read"), MemoryLineProblem(9, "is too long")))))
    }
}
