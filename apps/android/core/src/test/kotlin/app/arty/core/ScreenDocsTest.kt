package app.arty.core

import org.json.JSONObject
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals

class ScreenDocsTest {
    private val rules = ScreenRules("app.arty", emptyList())
    private val table = JSONObject(checkNotNull(javaClass.getResource("/phone-screens.json")).readText())
    private val screens = table.keys().asSequence().flatMap { table.getJSONArray(it).objects() }.associateBy { it.getString("name") }
    private val reasons = mapOf(
        ScreenWatch.SECRET to "a password, code, card or recovery phrase", ScreenWatch.PAYMENT to "paying, ordering or sending money",
        ScreenWatch.UNREADABLE_LETTERS to "letters it can't check", ScreenWatch.AMOUNT_SHOWN to "an amount of money",
    )

    private fun shown(row: JSONObject): String {
        val fields = row.getJSONArray("fields").objects()
        val said = fields.take(MOST_FIELDS).map { "${it.getString("role")} \"${ScreenList.shown(it.getString("label"))}\"${alsoKnown(it)}" }
        return (said + listOfNotNull("${fields.size - MOST_FIELDS} more".takeIf { fields.size > MOST_FIELDS })).joinToString(", ")
    }

    private fun alsoKnown(field: JSONObject): String = listOfNotNull(
        "a password".takeIf { field.optBoolean("password") }, "only digits".takeIf { field.optBoolean("digits") },
        field.optInt("most").takeIf { it > 0 }?.let { "at most $it characters" }, field.optString("also").takeIf { it.isNotEmpty() }?.let { "its tooltip or error: $it" },
        field.optString("typed").takeIf { it.isNotEmpty() }?.let { "typed: $it" },
    ).joinToString("") { " ($it)" }

    private fun line(name: String): String {
        val row = checkNotNull(screens[name]) { name }
        val screen = screenIn(row)
        val refused = rules.refusalOfScreen(screen)
        val unpressed = rules.refusalToPress(screen)
        val verdict = if (refused != null) "refused" else if (unpressed != null) "only read" else "allowed"
        return "| $name | ${shown(row)} | $verdict | ${(refused ?: unpressed)?.let(reasons::getValue) ?: "nothing of the kind on it"} |"
    }

    @Test
    fun `the eighty screens in the docs get the answers the docs give`() {
        val listed = File("../../../docs/phone-screens.md").readLines().filter { it.startsWith("| ") }.drop(1)
        assertEquals(80, listed.distinct().size)
        assertEquals(listed.map { line(it.split(" | ").first().removePrefix("| ")) }, listed)
    }

    private companion object {
        const val MOST_FIELDS = 4
    }
}
