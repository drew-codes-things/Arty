package app.arty.phone

import android.text.InputType
import android.view.accessibility.AccessibilityWindowInfo
import app.arty.core.AppFacts
import app.arty.core.ScreenField
import app.arty.core.ScreenRules
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue

class ScreenReaderTest {
    private val notes = "org.example.notes"
    private val rules = ScreenRules("app.arty", setOf(notes))

    private fun seen(vararg nodes: FakeNode?) = seenIn(listOf(FrontWindow(FakeNode(children = nodes.toList()))), notes)

    @Test
    fun `beside another app nothing is read, not even the app that may be worked`() {
        val mine = FakeNode("Milk")
        val other = FakeNode("A letter", belongsTo = "org.example.other")
        val both = seenIn(listOf(FrontWindow(mine), FrontWindow(other)), notes)
        assertEquals(setOf(notes, "org.example.other"), both.screen.packages)
        assertEquals(emptyList(), both.screen.fields)
        assertFalse(mine.hasBeenRead || other.hasBeenRead)
        assertEquals(emptyList(), seenIn(listOf(FrontWindow(other)), notes).screen.fields)
        assertEquals(1, seenIn(listOf(FrontWindow(mine)), notes).screen.fields.size)
    }

    @Test
    fun `the status bar with its clock is not read, so its clock may change`() {
        assertFalse(isInFront(AccessibilityWindowInfo.TYPE_SYSTEM, isInUse = false, isASmallPicture = false))
        assertTrue(isInFront(AccessibilityWindowInfo.TYPE_SYSTEM, isInUse = true, isASmallPicture = false))
        assertTrue(isInFront(AccessibilityWindowInfo.TYPE_APPLICATION, isInUse = false, isASmallPicture = false))
        assertFalse(isInFront(AccessibilityWindowInfo.TYPE_APPLICATION, isInUse = true, isASmallPicture = true))
    }

    @Test
    fun `a window or a part of it that can't be read leaves nothing to tell`() {
        assertEquals(emptySet(), seenIn(listOf(FrontWindow(FakeNode("Milk")), FrontWindow(null)), notes).screen.packages)
        assertEquals(emptySet(), seen(FakeNode("Milk"), null).screen.packages)
    }

    @Test
    fun `a button is handed out for a press only while it and its neighbours say what was read`() {
        val mail = FakeNode("Garden show", clickable = true)
        val archive = FakeNode("Archive", clickable = true)
        val screen = seen(mail, archive)
        assertSame(archive, screen.nodeIfUnchanged(1))
        mail.says = "Trip photos"
        assertNull(screen.nodeIfUnchanged(1))
        mail.says = "Garden show"
        assertSame(archive, screen.nodeIfUnchanged(1))
        archive.isStillThere = false
        assertNull(screen.nodeIfUnchanged(1))
    }

    @Test
    fun `words in a tooltip, an error or the title of a pane count for refusing`() {
        val box = FakeNode(hint = "Type here", editable = true)
        assertNull(rules.refusalOfScreen(seen(box).screen))
        for (hidden in listOf(FakeNode("Info", clickable = true, tooltip = "Enter your PIN"), FakeNode("Info", wrong = "Wrong passcode"), FakeNode(pane = "One-time code"))) {
            assertNotNull(rules.refusalOfScreen(seen(box, hidden).screen))
            assertNotNull(rules.refusalOfScreen(seen(box, FakeNode("More", clickable = true, children = listOf(hidden))).screen))
        }
    }

    @Test
    fun `a box for digits and a short box are known by what Android says of them`() {
        for (kind in listOf(InputType.TYPE_CLASS_NUMBER, InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD, InputType.TYPE_CLASS_PHONE)) {
            assertTrue(seen(FakeNode(hint = "Type here", editable = true, kindOfInput = kind)).screen.fields.single().takesOnlyDigits)
        }
        val words = seen(FakeNode(hint = "Type here", editable = true, kindOfInput = InputType.TYPE_CLASS_TEXT, longest = 6)).screen.fields.single()
        assertFalse(words.takesOnlyDigits)
        assertEquals(6, words.mostCharacters)
        assertEquals(ScreenField.Role.TEXT_BOX, words.role)
        assertEquals(0, seen(FakeNode(hint = "Type here", editable = true)).screen.fields.single().mostCharacters)
    }

    private val app = AppFacts(notes, "Chatter")
    private val icon = FakeNode(described = "Back", clickable = true, rows = 40..90)
    private fun bar(who: String) = FakeNode(clickable = true, children = listOf(FakeNode(who, rows = 40..60), FakeNode("online", rows = 65..80)), rows = 40..90)
    private val message = FakeNode("See you", rows = 140..200)

    @Test
    fun `the header is what is written at the top of the window, and names what is open`() {
        val screen = seen(icon, bar("Bob"), message).screen
        assertEquals(listOf(true, true, false), screen.fields.map { it.isInHeader })
        assertEquals("Bob, online", screen.nameOfWhatIsOpen(app))
        assertEquals("", seen(icon, message).screen.nameOfWhatIsOpen(app))
        assertFalse(screen.whatIsOpen() == seen(icon, bar("Sam"), message).screen.whatIsOpen())
        val lower = seenIn(listOf(FrontWindow(FakeNode(children = listOf(bar("Bob"))), top = -80)), notes).screen
        assertEquals("", lower.nameOfWhatIsOpen(app))
        val dense = seenIn(listOf(FrontWindow(FakeNode(children = listOf(message)), pixelsPerDp = 3f)), notes).screen
        assertEquals("See you", dense.nameOfWhatIsOpen(app))
    }

    @Test
    fun `a button with words at the top names nothing that is open`() {
        val cancel = FakeNode("Cancel", clickable = true, kind = "android.widget.Button", rows = 40..90)
        val screen = seen(cancel, message).screen
        assertTrue(screen.fields.first().isInHeader)
        assertEquals("", screen.nameOfWhatIsOpen(app))
        assertEquals("Bob, online", seen(cancel, bar("Bob"), message).screen.nameOfWhatIsOpen(app))
    }

    @Test
    fun `a large heading, the title of a pane, the window's title and what is selected count as well`() {
        assertEquals("Garden", seen(icon, FakeNode("Garden", heading = true, rows = 150..220)).screen.nameOfWhatIsOpen(app))
        assertEquals("", seen(icon, FakeNode("Today", heading = true, rows = 500..540)).screen.nameOfWhatIsOpen(app))
        assertFalse(seen(FakeNode(pane = "Sam")).screen.whatIsOpen() == seen(FakeNode(pane = "Bob")).screen.whatIsOpen())
        assertEquals("Sam", seenIn(listOf(FrontWindow(FakeNode(children = listOf(message)), title = "Sam")), notes).screen.nameOfWhatIsOpen(app))
        assertTrue(seen(FakeNode("Sam", clickable = true, selected = true)).screen.fields.single().isSelected)
        assertTrue(seen(FakeNode("Milk", clickable = true, checked = true)).screen.fields.single().isChecked)
    }

    @Test
    fun `a menu over the screen isn't its header, but the question of a dialog is`() {
        val chat = FrontWindow(FakeNode(children = listOf(icon, bar("Bob"), message)), title = "Chat")
        val before = seenIn(listOf(chat), notes).screen
        val menu = FrontWindow(FakeNode(children = listOf(FakeNode("Delete", clickable = true, rows = 45..80))), title = "Popup:1f", isWholeWidth = false)
        assertEquals(before.whatIsOpen(), seenIn(listOf(menu, chat), notes).screen.whatIsOpen())
        val dialog = FrontWindow(FakeNode(children = listOf(FakeNode("Delete all of it?", rows = 420..460))), top = 400, isWholeWidth = false)
        assertFalse(before.whatIsOpen() == seenIn(listOf(dialog, chat), notes).screen.whatIsOpen())
    }

    @Test
    fun `no button is handed out once the header says something else`() {
        val name = FakeNode("Sam", rows = 40..90)
        val send = FakeNode("Send", clickable = true)
        val screen = seen(name, *Array(5) { FakeNode("line $it") }, send)
        assertSame(send, screen.nodeIfUnchanged(6))
        name.says = "Bob"
        assertNull(screen.nodeIfUnchanged(6))
    }
}
