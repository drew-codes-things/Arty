package app.arty.core

import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class HomeDevicesTest {
    private val lamp = """{"id":"light.desk","name":"Desk lamp","room":"Study","kind":"Light","may":"Arty can read it.","change":""}"""
    private val lock = """{"id":"lock.front","name":"Front lock","room":"","kind":"Lock","may":"Arty can read it.","change":"Arty may also lock it."}"""

    private fun page(value: String = "{}", devices: String = "$lamp,$lock", more: String = """"home_answers":true,"why_no_list":"","notes":[]""") =
        SettingsGroup.fromJson(
            JSONObject(
                """{"group":"home","label":"Home devices","revision":"h1","can_change":true,$more,"devices":[$devices],
                "settings":[{"name":"home_devices","label":"Devices Arty may use","kind":"home_devices","value":$value,"limits":{"most":60}}]}""",
            ),
        )

    private fun draftOf(view: SettingsGroup) = SettingsForm.drafts(view).getValue("home_devices") as DevicesDraft

    private fun sent(view: SettingsGroup, draft: DevicesDraft) = SettingsForm.changedValues(view, mapOf("home_devices" to draft))

    @Test
    fun `reads each device and nothing is ticked at the start`() {
        val view = page()
        val (first, second) = view.home.devices
        assertEquals(listOf("Desk lamp", "Study, Light, light.desk", "Arty can read it.", ""), listOf(first.name, first.facts, first.may, first.change))
        assertEquals("Lock, lock.front", second.facts)
        assertEquals(emptyMap(), draftOf(view).ticks)
        assertEquals(emptyMap(), sent(view, draftOf(view)))
    }

    @Test
    fun `sends every ticked device with its second tick`() {
        val view = page("""{"light.desk":"allowed"}""")
        val draft = draftOf(view).withUse("lock.front", true).withChange("lock.front", true)
        assertEquals(mapOf("home_devices" to mapOf("light.desk" to "allowed", "lock.front" to "may change")), sent(view, draft))
        assertTrue(draft.isUsed("lock.front") && draft.mayChange("lock.front"))
        assertEquals(mapOf("home_devices" to emptyMap<String, String>()), sent(view, draftOf(view).withUse("light.desk", false)))
    }

    @Test
    fun `taking the first tick away takes the second away for good`() {
        val draft = draftOf(page("""{"lock.front":"may change"}""")).withUse("lock.front", false)
        assertFalse(draft.mayChange("lock.front"))
        assertFalse(draft.withUse("lock.front", true).mayChange("lock.front"))
        assertFalse(draft.withChange("lock.front", true).isUsed("lock.front"))
        assertEquals("allowed", draftOf(page("""{"lock.front":"may change"}""")).withChange("lock.front", false).ticks["lock.front"])
    }

    @Test
    fun `the search is there with more than 20 devices and looks at name, room, kind and id`() {
        val many = (1..21).joinToString(",") { """{"id":"light.a$it","name":"Lamp $it","room":"${if (it == 7) "Attic" else "Cellar"}","kind":"Light"}""" }
        assertFalse(page().home.hasSearch)
        val home = page(devices = many).home
        assertTrue(home.hasSearch)
        assertEquals(21, home.found("  ").size)
        assertEquals(listOf("light.a7"), home.found("attic LAMP").map { it.id })
        assertEquals(listOf("light.a21"), home.found("light.a21").map { it.id })
        assertEquals("21 devices", home.countWords("", 21))
        assertEquals("1 of 21 devices", home.countWords("attic", 1))
        assertEquals("No device matches.", home.countWords("nothing", 0))
    }

    @Test
    fun `says why there is no list and what is missing`() {
        val off = page(more = """"home_answers":false,"why_no_list":"It can't be reached.","notes":[]""").home
        assertEquals(false to "It can't be reached.", off.answers to off.whyNoList)
        assertEquals(listOf("No rooms."), page(more = """"notes":["No rooms."]""").home.notes)
    }

    @Test
    fun `puts a refusal beside its device`() {
        val view = page()
        val placed = SettingsForm.place(view, SettingsForm.drafts(view), mapOf("home_devices/lock.front" to "Not this one.", "home_devices" to "Too many."))
        assertEquals(mapOf("home_devices/lock.front" to "Not this one."), placed.entries)
        assertEquals(mapOf("home_devices" to "Too many."), placed.fields)
    }
}
