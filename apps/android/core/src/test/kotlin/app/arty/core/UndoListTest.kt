package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class UndoListTest {
    private val note = UndoEntry("notes-3-ab", "notes", "Note \"milk\"", "Added by Arty", canUndo = true, created = 1_000.0, secondsLeft = null)
    private val email = note.copy(id = "held-1", kind = "send", what = "Email to Sam", state = "Not sent yet", secondsLeft = 7.2)

    @Test
    fun `a held send says when it goes ahead and an added thing keeps the server's words`() {
        assertEquals("Not sent yet, goes ahead in 8 seconds", UndoPage.state(email))
        assertEquals("Not sent yet, goes ahead in 1 second", UndoPage.state(email.copy(secondsLeft = 0.4)))
        assertEquals("Added by Arty", UndoPage.state(note))
    }

    @Test
    fun `an added thing can be undone until the server's window ends`() {
        assertEquals(8_200.0, UndoPage.until(note, windowMinutes = 120))
        assertNull(UndoPage.until(email, windowMinutes = 120))
        assertNull(UndoPage.until(note.copy(canUndo = false), windowMinutes = 120))
        assertNull(UndoPage.until(note, windowMinutes = 0))
    }

    @Test
    fun `the page looks again only while something counts down`() {
        assertTrue(UndoPage.isCounting(listOf(note, email)))
        assertFalse(UndoPage.isCounting(listOf(note)))
    }

    @Test
    fun `an older server is named instead of a bare not found`() {
        assertEquals(UndoPage.NOT_THERE_YET, UndoPage.problem(ArtyException(404, "not found", fromBrain = true)))
        assertEquals("Slow down.", UndoPage.problem(ArtyException(429, "Slow down.", fromBrain = true)))
    }
}
