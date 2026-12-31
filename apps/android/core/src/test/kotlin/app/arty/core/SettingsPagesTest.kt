package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SettingsPagesTest {
    private val asked = """{"error":{"message":"m"},"type":"needs_yes","asks":[{"setting":"a","sentence":"One."},{"setting":"b","sentence":"Two."}]}"""
    private val group = SettingsGroup("models", "Models", "r2", true, "", true, emptyList(), emptyList(), emptyList(), emptyList(), "")

    private fun refusing(status: Int, body: String, message: String = "m"): (SettingsYes?) -> SettingsStep = { throw ArtyException(status, message, fromBrain = true, body = body) }

    @Test
    fun `a risky change asks first, then the same sentences go with the typed key`() {
        val step = SettingsPages.attempt(null, refusing(409, asked))
        assertEquals(SettingsStep.AskYes(listOf("One.", "Two.")), step)
        var sent: SettingsYes? = null
        val yes = SettingsYes(listOf("One.", "Two."), "owner")
        assertEquals(SettingsStep.Done(group), SettingsPages.attempt(yes) { sent = it; SettingsStep.Done(group) })
        assertEquals(yes, sent)
    }

    @Test
    fun `a wrong key is told at the key, with the question still there`() {
        val body = """{"error":{"message":"m"},"type":"needs_key","asks":[]}"""
        assertEquals(SettingsStep.AskYes(listOf("One."), "Wrong key."), SettingsPages.attempt(SettingsYes(listOf("One."), "x"), refusing(403, body, "Wrong key.")))
        assertEquals(SettingsStep.Refused("Wrong key."), SettingsPages.attempt(null, refusing(403, body, "Wrong key.")))
    }

    @Test
    fun `a wrong key is told as such when its page was left, and a first question as a question`() {
        assertEquals("About the change on the page you left: Wrong key. It wasn't made. Open its page again to make it.",
            SettingsPages.afterLeaving(SettingsStep.AskYes(listOf("One."), "Wrong key.")))
        assertEquals(SettingsPages.NEEDS_YES_THERE, SettingsPages.afterLeaving(SettingsStep.AskYes(listOf("One."))))
    }

    @Test
    fun `a question with a code keeps the code, also after a wrong key`() {
        val question = """{"error":{"message":"m","type":"needs_approval","agree":"c0de"}}"""
        val asked = SettingsPages.attempt(null) { throw ArtyException(409, "Mist gets it.", fromBrain = true, body = question) }
        assertEquals(SettingsStep.AskYes(listOf("Mist gets it."), agree = "c0de"), asked)
        val yes = SettingsYes(listOf("Mist gets it."), "x", "c0de")
        val again = SettingsPages.attempt(yes) { throw ArtyException(403, "Wrong key.", fromBrain = true, body = """{"type":"needs_key"}""") }
        assertEquals(SettingsStep.AskYes(listOf("Mist gets it."), "Wrong key.", "c0de"), again)
    }

    @Test
    fun `other refusals are told apart`() {
        assertEquals(SettingsStep.Problems(mapOf("a" to "Bad.")), SettingsPages.attempt(null, refusing(400, """{"problems":{"a":"Bad."}}""")))
        assertEquals(SettingsStep.Elsewhere("Changed."), SettingsPages.attempt(null, refusing(409, """{"type":"changed_elsewhere"}""", "Changed.")))
        assertEquals(SettingsStep.Refused("Full."), SettingsPages.attempt(null, refusing(503, "not json", "Full.")))
    }

    @Test
    fun `only a refusal of Arty itself asks for its own key`() {
        assertTrue(SettingsPages.needsOwnKey(ArtyException(403, "no", fromBrain = true)))
        assertEquals(false, SettingsPages.needsOwnKey(ArtyException(403, "lapsed", accessLapsed = true)))
        assertEquals(false, SettingsPages.needsOwnKey(ArtyException(500, "no", fromBrain = true)))
        assertEquals(SettingsPages.UNKNOWN_KEY, SettingsPages.keyProblem(ArtyException(ArtyClient.IDENTITY_NOT_PROVEN, "long")))
        assertEquals("no", SettingsPages.keyProblem(ArtyException(403, "no", fromBrain = true)))
    }

    private fun change(vararg parts: Pair<String, Any?>) = SettingsChange(mapOf("setting" to "s", "label" to "Tools", *parts))

    @Test
    fun `an earlier change is said as on the iPhone`() {
        assertEquals("Tools: off \u2192 on", change("before" to false, "after" to true).words)
        assertEquals("Tools: not set \u2192 nothing", change("before" to null, "after" to "").words)
        assertEquals("Tools: added a, b; took out c", change("added" to listOf("a", "b"), "removed" to listOf("c")).words)
        assertEquals("Tools: took out c", change("added" to emptyList<Any?>(), "removed" to listOf("c")).words)
        assertEquals("Tools, mist: new key", change("item" to "mist", "new_key" to true).words)
        assertEquals("Tools, mist: took out Mist", change("item" to "mist", "before" to mapOf("name" to "Mist"), "after" to null).words)
        assertEquals("Tools, mist: added Mist", change("item" to "mist", "before" to null, "after" to mapOf("name" to "Mist")).words)
        assertEquals("Tools, mist: changed", change("item" to "mist", "before" to mapOf("name" to "Mist", "a" to 1L), "after" to mapOf("name" to "Mist")).words)
        assertEquals("Tools, g: 5 \u2192 0.5", change("item" to "g", "before" to 5L, "after" to 0.5).words)
        assertEquals("Tools: ${"x".repeat(160)}... \u2192 nothing", change("before" to listOf("x".repeat(161)), "after" to emptyList<Any?>()).words)
    }

    @Test
    fun `undoing a removed connection asks for the key that was lost`() {
        val gone = change("item" to "mist", "before" to mapOf("name" to "Mist", "has_key" to true), "after" to null)
        val version = SettingsVersion(4, 1.0, "Sam's phone", "Connections", listOf(gone))
        assertEquals("mist" to "Mist", version.lostKey(mapOf("providers/mist" to "Type its key.")))
        assertNull(version.lostKey(mapOf("providers/other" to "No.")))
        assertNull(version.copy(changes = listOf(change("item" to "mist", "before" to mapOf("name" to "Mist", "has_key" to false)))).lostKey(mapOf("providers/mist" to "x")))
    }

    @Test
    fun `nothing that is typed can be read from a printed value`() {
        val yes = SettingsYes(listOf("One."), "owner-secret")
        assertEquals(false, yes.toString().contains("owner-secret"))
        val card = Connections.newCard(group.copy(styles = listOf("chat"), replyLimitFields = listOf("max_tokens")), "n").copy(key = "service-secret", headers = "X: header-secret")
        assertEquals(false, card.toString().contains("secret"))
    }
}
