package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SettingsFormTest {
    private fun setting(name: String, kind: String, value: String, limits: String = "{}", fixed: String = "[]", more: String = "") =
        """{"name":"$name","label":"Label of $name","help":"","kind":"$kind","value":$value,"limits":$limits,"fixed":$fixed$more}"""

    private fun view(vararg settings: String, more: String = "") = SettingsGroup.fromJson(JSONObject(
        """{"group":"models","label":"Models","revision":"r1","can_change":true,"why_not":"","engine_answers":true,
            "models":[{"name":"qwen3:8b","label":"Qwen"},{"name":"gemma","label":"gemma"}],"settings":[${settings.joinToString(",")}]$more}""",
    ))

    private fun changed(view: SettingsGroup, name: String, draft: FieldDraft) =
        SettingsForm.changedValues(view, SettingsForm.drafts(view) + (name to draft))

    @Test
    fun `a page that was only opened changes nothing, whatever the kind`() {
        val view = view(
            setting("a", "switch", "true"), setting("b", "number", "8192", """{"low":1,"high":9,"unit":"tokens"}"""), setting("c", "model", "\"gone\""),
            setting("d", "models", """["old","gemma"]"""), setting("e", "names", """["post","mine"]""", fixed = """["post"]"""),
            setting("f", "model_labels", """{"gemma":"G"}"""), setting("g", "model_numbers", """{"gemma":4096}"""),
            setting("h", "model_sampling", """{"gemma":{"temperature":0.7,"seed":3}}""", """{"fields":{"temperature":[0,2]}}"""),
            setting("i", "choices", """["x"]""", """{"choices":["x","y"]}"""), setting("j", "online_model", "\"\""),
        )
        assertEquals(emptyMap(), SettingsForm.changedValues(view, SettingsForm.drafts(view)))
        assertEquals(10, SettingsForm.drafts(view).size)
    }

    @Test
    fun `a kind this app does not know is left out`() {
        assertEquals(emptyMap(), SettingsForm.drafts(view(setting("new", "picture", "1"))))
    }

    @Test
    fun `a number is sent as a number, an empty one as the default and anything else as typed`() {
        val view = view(setting("n", "number", "5", """{"low":5,"high":60,"unit":"seconds"}"""))
        assertEquals(mapOf<String, Any?>("n" to 7L), changed(view, "n", TextDraft(" 7 ")))
        assertEquals(mapOf<String, Any?>("n" to 0.5), changed(view, "n", TextDraft("0,5")))
        assertEquals(mapOf<String, Any?>("n" to null), changed(view, "n", TextDraft("")))
        assertEquals(mapOf<String, Any?>("n" to "many"), changed(view, "n", TextDraft("many")))
        assertEquals("Label of n (5 to 60 seconds)", SettingsForm.numberLabel(view.settings.single()))
    }

    @Test
    fun `entries that stay on a list are shown apart and always sent`() {
        val view = view(setting("w", "names", """["post","mine"]""", fixed = """["post","send"]"""))
        assertEquals(TextDraft("mine"), SettingsForm.drafts(view)["w"])
        assertEquals(listOf("post"), SettingsForm.keptEntries(view.settings.single()))
        assertEquals(mapOf<String, Any?>("w" to listOf("post", "other", "more")), changed(view, "w", TextDraft("other\n\n more \npost")))
    }

    @Test
    fun `ticked names keep their order and new ones come last`() {
        val view = view(setting("m", "models", """["old","gemma"]"""))
        val setting = view.settings.single()
        assertEquals(listOf("qwen3:8b" to "Qwen (qwen3:8b)", "gemma" to "gemma", "old" to "old"), SettingsForm.options(view, setting))
        assertEquals(mapOf<String, Any?>("m" to listOf("old", "gemma", "qwen3:8b")), changed(view, "m", TicksDraft(setOf("qwen3:8b", "gemma", "old"))))
    }

    @Test
    fun `a model can be left unpicked only where the server allows it`() {
        val view = view(setting("must", "model", "\"gemma\"", """{"required":true}"""), setting("may", "model", "\"\""))
        assertEquals(listOf("qwen3:8b", "gemma"), SettingsForm.options(view, view.settings[0]).map { it.first })
        assertEquals("" to "Nothing picked", SettingsForm.options(view, view.settings[1]).first())
    }

    @Test
    fun `an online model is named with its service, and one that is gone stays pickable`() {
        val view = view(
            setting("providers", "connections", """{"mist":{"name":"Mist","address":"","models":[{"model":"big","label":"Big one"},{"model":"small","label":null}]}}"""),
            setting("auto_model", "online_model", "\"remote/online/gone/x\""),
        )
        assertEquals(
            listOf("" to "Nothing picked", "remote/online/mist/big" to "Big one (Mist)", "remote/online/mist/small" to "small (Mist)", "remote/online/gone/x" to "remote/online/gone/x"),
            SettingsForm.options(view, view.settings[1]),
        )
    }

    @Test
    fun `a table sends only what is filled in and keeps numbers it has no field for`() {
        val view = view(
            setting("l", "model_labels", """{"gemma":"G"}"""),
            setting("s", "model_sampling", """{"gemma":{"temperature":0.7,"seed":3}}""", """{"fields":{"temperature":[0,2],"top_k":[1,100]}}"""),
        )
        assertEquals(listOf("qwen3:8b", "gemma"), SettingsForm.items(view, view.settings[0]).map { it.first })
        assertEquals(mapOf<String, Any?>("l" to mapOf("qwen3:8b" to "Q")), changed(view, "l", TableDraft(mapOf("qwen3:8b" to " Q ", "gemma" to " "))))
        val sampling = SamplingDraft(mapOf("gemma" to mapOf("temperature" to "", "top_k" to "40"), "qwen3:8b" to mapOf("temperature" to "")))
        assertEquals(mapOf<String, Any?>("s" to mapOf("gemma" to mapOf("top_k" to 40L, "seed" to 3L))), changed(view, "s", sampling))
        assertEquals("Variety (temperature), 0 to 2", SettingsForm.samplingLabel("temperature", view.settings[1]))
    }

    @Test
    fun `a problem lands at its field, at its entry, or under the form`() {
        val view = view(setting("n", "number", "5"), setting("l", "model_labels", """{"gemma":"G"}"""), setting("w", "names", "[]"))
        val placed = SettingsForm.place(
            view, SettingsForm.drafts(view),
            linkedMapOf("other" to "Unknown.", "l/gemma" to "Too long.", "n" to "Too low.", "w/bad" to "Not a tool."),
        )
        assertEquals(mapOf("n" to "Too low.", "w" to "bad: Not a tool."), placed.fields)
        assertEquals(mapOf("l/gemma" to "Too long."), placed.entries)
        assertEquals(listOf("Unknown."), placed.others)
        assertEquals("l/gemma", placed.first)
    }

    private val saved = """{"id":"mist","name":"Mist","address":"https://m.example/v1","style":"chat","has_key":true,"header_names":["X-Team"],
        "models":[{"model":"big","label":null,"input_price":1,"output_price":2.5}],"monthly_cap":10,"timeout_seconds":60,"reply_limit_field":"max_tokens","month":3}"""

    private fun connections() = view(
        setting("providers", "connections", """{"mist":$saved}"""),
        more = ""","styles":["chat","messages"],"reply_limit_fields":["max_tokens","max_completion_tokens"]""",
    )

    private fun cards(view: SettingsGroup) = (SettingsForm.drafts(view)["providers"] as ConnectionsDraft).cards

    @Test
    fun `a saved connection that was not touched is sent back as it was, one that was says only what was typed`() {
        val view = connections()
        val card = cards(view).single()
        assertEquals(emptyMap(), SettingsForm.changedValues(view, SettingsForm.drafts(view)))
        assertTrue(card.key.isEmpty() && card.headers.isEmpty())
        val new = Connections.newCard(view, "card-2").copy(shortName = "two", name = "Two")
        val both = changed(view, "providers", ConnectionsDraft(listOf(card, new)))["providers"] as Map<*, *>
        assertEquals(card.saved, both["mist"])
        assertEquals("60", new.timeout)
        val typed = Connections.read(card.copy(key = " k2 ", headers = "X-Team: home\nbare", cap = ""))
        assertEquals("k2", typed["key"])
        assertEquals(mapOf("X-Team" to "home", "bare" to ""), typed["headers"])
        assertEquals(null, typed["monthly_cap"])
        assertFalse("has_key" in typed || "header_names" in typed || "month" in typed)
        assertEquals(listOf(mapOf("model" to "big", "label" to null, "input_price" to 1L, "output_price" to 2.5)), typed["models"])
        assertFalse("key" in Connections.read(card.copy(name = "Other")))
    }

    @Test
    fun `a connection without a short name, or with one twice, is stopped before anything is sent`() {
        val view = connections()
        val card = cards(view).single()
        val unnamed = Connections.newCard(view, "n")
        assertEquals("n" to "Give this connection a short name first.", Connections.ownProblem(listOf(card, unnamed)))
        assertEquals("n" to "Another connection already has this short name.", Connections.ownProblem(listOf(card, unnamed.copy(shortName = "mist"))))
        assertNull(Connections.ownProblem(listOf(card, unnamed.copy(shortName = "two"))))
    }

    @Test
    fun `a removed connection is left out`() {
        assertEquals(mapOf<String, Any?>("providers" to emptyMap<String, Any?>()), changed(connections(), "providers", ConnectionsDraft(emptyList())))
    }
}
