package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ScreenPlanTest {
    private fun plan(steps: String, app: String = "Notes") = ScreenPlan.read(JSONObject("""{"app":"$app","steps":[$steps]}"""))

    @Test
    fun `the card names the app, every step and the exact words to be typed`() {
        val card = assertNotNull(plan("""{"do":"tap","label":"Search","place":4},{"do":"type","label":"Find","text":"milk & eggs"},{"do":"scroll_down"},{"do":"back"}""")).card("Notes")
        assertEquals(
            listOf("App: Notes", "1. Tap \"Search\" (number 4 on the screen)", "2. Type into \"Find\", replacing what is there: milk & eggs",
                "3. Scroll down", "4. Go back", "At the end Arty reads the words on that app's screen."),
            card.lines,
        )
        assertEquals("Let Arty work this app?", card.title)
        assertEquals("Let Arty read this app's screen?", assertNotNull(plan("")).card().title)
    }

    @Test
    fun `buttons that buy, pay, send, delete, post or confirm are named as such`() {
        for ((label, words) in mapOf(
            "Buy now" to "buy something", "Place order" to "buy something", "Pay £12" to "pay", "Send" to "send something", "Delete chat" to "delete something",
            "Post" to "post something", "OK" to "confirm something", "Confirm" to "confirm something", "Löschen" to "delete something", "Call" to "call someone",
        )) {
            val line = ScreenStep(ScreenStep.Kind.TAP, label).inWords()
            assertTrue(line.contains("CAREFUL") && line.contains(words), line)
        }
        for (label in listOf("Jazz", "Pages", "Search", "Bookmarks", "Similar", "Display", "Settings")) {
            assertEquals("Tap \"$label\"", ScreenStep(ScreenStep.Kind.TAP, label).inWords())
        }
    }

    @Test
    fun `no pattern uses the flag that Android's own regular expressions refuse`() {
        val sources = java.io.File("src/main/kotlin").walkTopDown().filter { it.extension == "kt" }.toList()
        assertTrue(sources.isNotEmpty())
        assertEquals(emptyList(), sources.filter { "(?U" in it.readText() }.map { it.name })
    }

    @Test
    fun `a plan with anything odd in it is dropped whole`() {
        for (steps in listOf(
            """{"do":"swipe"}""", """{"do":"tap"}""", """{"do":"tap","label":"a","text":"b"}""", """{"do":"type","label":"a"}""", """{"do":"back","label":"Send"}""",
            """{"do":"tap","label":"a\u202eb"}""", """{"do":"type","label":"a","text":"hi\u200bthere"}""", """{"do":"type","label":"a","text":"one\ntwo"}""",
            """{"do":"tap","label":"${"x".repeat(81)}"}""", """{"do":"type","label":"a","text":"${"x".repeat(501)}"}""", """{"do":"tap","label":"a","place":-1}""",
            """{"do":"tap","label":"a","place":"4"}""", """{"do":"tap","label":" a"}""", """"tap"""", List(13) { """{"do":"back"}""" }.joinToString(","),
        )) {
            assertNull(plan(steps), steps)
        }
        assertNull(plan("", app = ""))
        assertNull(ScreenPlan.read(JSONObject("""{"app":"Notes"}""")))
    }

    @Test
    fun `an action with a plan is read from the reply, saved and read again`() {
        val (text, action) = PhoneAction.split(
            "Look at the card.\n\n<phone-action>{\"kind\":\"screen\",\"screen\":{\"app\":\"Notes\",\"steps\":[{\"do\":\"tap\",\"label\":\"New\"}]}}</phone-action>")
        assertEquals("Look at the card.", text)
        val asked = assertNotNull(action)
        assertEquals(ScreenPlan("Notes", listOf(ScreenStep(ScreenStep.Kind.TAP, "New"))), asked.screen)
        assertEquals(asked, PhoneAction.fromJson(asked.toJson()))
        assertTrue(asked.needsAllowCard)
        assertNull(PhoneAction.fromJson("""{"kind":"screen"}"""))
        assertNull(PhoneAction.fromJson("""{"kind":"screen","screen":{"app":"Notes","steps":[{"do":"tap"}]}}"""))
    }

    @Test
    fun `the card says where it will act, in the words of the screen`() {
        fun lines(vararg steps: ScreenStep) = ScreenPlan("Signal", steps.toList(), reading = 7).card("Signal", "Bob, online").lines
        assertEquals("Send to Bob, online in Signal", lines(ScreenStep(ScreenStep.Kind.TYPE, text = "hi"), ScreenStep(ScreenStep.Kind.TAP, "Send"))[1])
        for (label in listOf("Invia", "Wyślij", "Verstuur", "Skicka", "Enviar", "Envoyer", "Senden")) {
            assertEquals("Send to Bob, online in Signal", lines(ScreenStep(ScreenStep.Kind.TAP, label))[1], label)
        }
        assertEquals("On this screen only: Bob, online in Signal", lines(ScreenStep(ScreenStep.Kind.TAP, "Archive"))[1])
        assertTrue(lines(ScreenStep(ScreenStep.Kind.TAP, "Archive"))[2].contains("CAREFUL: this button may archive something"))
        assertEquals(3, ScreenPlan("Signal", listOf(ScreenStep(ScreenStep.Kind.BACK))).card("Signal").lines.size)
    }

    private val box = ScreenField.Role.TEXT_BOX
    private val typeHello = ScreenStep(ScreenStep.Kind.TYPE, "Message", text = "hello")
    private val tapSend = ScreenStep(ScreenStep.Kind.TAP, "Send")

    private fun written(vararg fields: ScreenField, open: String = "Compose", steps: List<ScreenStep> = listOf(typeHello, tapSend)): List<String> {
        val rest = listOf(ScreenField(box, "Message"), ScreenField(ScreenField.Role.BUTTON, "Send"))
        return ScreenPlan("Mail", steps, reading = 7).card("Mail", open, ScreenSeen(setOf("org.example.mail"), fields.toList() + rest)).lines
    }

    @Test
    fun `the card of a message names everyone it goes to`() {
        val subject = ScreenField(box, "Subject")
        fun text(words: String) = ScreenField(ScreenField.Role.TEXT, words)
        fun chip(words: String) = ScreenField(ScreenField.Role.BUTTON, words)
        val sam = "Send to sam@example.com in Mail"
        for (fields in listOf(
            listOf(ScreenField(box, "To", typed = "sam@example.com"), subject), listOf(ScreenField(box, "An:", typed = "sam@example.com"), subject),
            listOf(text("To"), ScreenField(box, "", typed = "sam@example.com"), subject), listOf(text("To: sam@example.com"), subject),
            listOf(text("To"), text("sam@example.com"), subject), listOf(ScreenField(box, "To"), chip("sam@example.com"), chip("Add Cc"), subject),
        )) assertEquals(sam, written(*fields.toTypedArray())[1], fields.toString())
        assertEquals("Send to Sam, bob@example.com, eve@example.com in Mail",
            written(ScreenField(box, "To", typed = "Sam, bob@example.com"), ScreenField(box, "Cc"), ScreenField(box, "Bcc", typed = "eve@example.com"), subject)[1])
        assertEquals("On this screen only: Compose in Mail", written(ScreenField(box, "To", typed = "sam@example.com"))[2])
        assertEquals("The message goes to sam@example.com", written(ScreenField(box, "To", typed = "sam@example.com"), steps = listOf(typeHello))[1])
        val long = "sam@example.com" + ".example".repeat(20)
        assertEquals("Send to $long in Mail", written(ScreenField(box, "To", typed = long))[1])
    }

    @Test
    fun `who the card itself puts in is who it names`() {
        val steps = listOf(ScreenStep(ScreenStep.Kind.TYPE, "To", text = "bob@example.com"), typeHello, tapSend)
        assertEquals("Send to bob@example.com in Mail", written(ScreenField(box, "To", typed = "sam@example.com"), steps = steps)[1])
        assertEquals("Send to bob@example.com in Mail", written(ScreenField(box, "To"), steps = listOf(steps[0].copy(place = 1), tapSend))[1])
    }

    @Test
    fun `the card says when it can't see who a message goes to`() {
        val unseen = "Arty can't see who this message goes to. Please check it before you press Allow."
        val from = listOf(ScreenField(ScreenField.Role.TEXT, "From"), ScreenField(ScreenField.Role.BUTTON, "me@example.com"))
        for (fields in listOf(listOf(ScreenField(box, "To")), listOf(ScreenField(box, "Subject")), emptyList(), listOf(ScreenField(box, "To")) + from,
            listOf(ScreenField(box, "To"), ScreenField(ScreenField.Role.BUTTON, "Expand")))) {
            assertEquals(listOf(unseen, "On this screen only: Compose in Mail"), written(*fields.toTypedArray()).subList(1, 3), fields.toString())
        }
        assertEquals("Arty can't see everyone this message goes to, only eve@example.com. Please check it before you press Allow.",
            written(ScreenField(box, "To"), ScreenField(box, "Cc", typed = "eve@example.com"))[1])
        assertEquals("Arty can't see everyone this message goes to, only sam@example.com. Please check it before you press Allow.",
            written(ScreenField(box, "To", typed = "sam@example.com"), ScreenField(ScreenField.Role.BUTTON, "Bob Smith"))[1])
        assertEquals(unseen, written(open = "Neue Nachricht")[1])
    }

    @Test
    fun `words in a chat don't change who the card names`() {
        assertEquals("Send to Bob, online in Mail", written(ScreenField(ScreenField.Role.TEXT, "To: Mum"), open = "Bob, online")[1])
        val quoted = ScreenPlan("Mail", listOf(tapSend)).card("Mail", "Compose", ScreenSeen(emptySet(), listOf(
            ScreenField(box, "To"), ScreenField(box, "Message"), ScreenField(ScreenField.Role.TEXT, "To: mum@example.com"))))
        assertTrue(quoted.lines[1].startsWith("Arty can't see who"))
    }

    @Test
    fun `the number of the reading comes with the plan and is kept with it`() {
        val plan = assertNotNull(ScreenPlan.read(JSONObject("""{"app":"Notes","reading":4611686018427,"steps":[{"do":"back"}]}""")))
        assertEquals(4611686018427, plan.reading)
        assertEquals(plan, ScreenPlan.read(plan.toJson()))
        assertEquals(12, assertNotNull(ScreenPlan.read(JSONObject("""{"app":"Notes","reading":12,"steps":[]}"""))).reading)
        for (odd in listOf("\"12\"", "-1", "1.5", "true")) assertNull(ScreenPlan.read(JSONObject("""{"app":"Notes","reading":$odd,"steps":[]}""")), odd)
    }
}
