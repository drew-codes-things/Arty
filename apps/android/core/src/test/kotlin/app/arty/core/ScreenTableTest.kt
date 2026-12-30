package app.arty.core

import app.arty.core.ScreenField.Role
import org.json.JSONArray
import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

internal fun JSONArray.objects(): List<JSONObject> = (0 until length()).map(::getJSONObject)

internal fun screenIn(row: JSONObject) = ScreenSeen(setOf("org.example.any"), row.getJSONArray("fields").objects().map { field ->
    val label = field.getString("label")
    ScreenField(
        Role.entries.first { it.word == field.getString("role") }, label, field.optString("says", label), field.optString("id"),
        isPassword = field.optBoolean("password"), typed = field.optString("typed"), alsoThere = field.optString("also"),
        takesOnlyDigits = field.optBoolean("digits"), mostCharacters = field.optInt("most"),
    )
})

class ScreenTableTest {
    private val rules = ScreenRules("app.arty", emptyList())
    private val table = JSONObject(checkNotNull(javaClass.getResource("/phone-screens.json")).readText())

    private fun rows(name: String): List<JSONObject> = table.getJSONArray(name).objects()

    private fun namesWhere(name: String, isRefused: Boolean) = namesWhere(name, isRefused, rules::refusalOfScreen)

    private fun namesWhere(name: String, isRefused: Boolean, refusal: (ScreenSeen) -> String?) =
        rows(name).filter { (refusal(screenIn(it)) != null) == isRefused }.map { it.getString("name") }

    @Test
    fun `every screen about paying, ordering, transferring or a secret is refused`() {
        assertTrue(rows("refused").size >= 40)
        assertEquals(emptyList(), namesWhere("refused", isRefused = false))
    }

    @Test
    fun `ordinary screens can be worked`() {
        assertTrue(rows("ordinary").size >= 20)
        assertEquals(emptyList(), namesWhere("ordinary", isRefused = true))
    }

    @Test
    fun `a screen that shows an amount of money can be read, and nothing on it is pressed`() {
        assertTrue(rows("read_only").size >= 20)
        assertEquals(emptyList(), namesWhere("read_only", isRefused = true))
        assertEquals(emptyList(), namesWhere("read_only", isRefused = false, rules::refusalToPress))
        assertEquals(listOf("notes: an amount by itself"), namesWhere("ordinary", isRefused = true, rules::refusalToPress))
    }
}
