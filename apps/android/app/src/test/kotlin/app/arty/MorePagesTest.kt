package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class MorePagesTest {
    private fun labels() = Tab.entries.filterNot { it.inBar }.map { it.label }

    @Test
    fun `the Undo page comes after Answer later, as on the iPhone`() {
        assertEquals("Undo", labels()[labels().indexOf("Answer later") + 1])
    }

    @Test
    fun `the pages come in the iPhone's order, with those only this app has at the end`() {
        val expected = listOf("Schedules", "Check-ins", "Lectures", "Memory", "Answer later", "Undo", "Computers", "Arty's PC", "Arty's settings", "ArtyBox", "Notifications", "Work other apps", "Hey Arty")
        assertEquals(expected, labels())
    }

    private val main = File("src/main/kotlin/app/arty/MainActivity.kt").readText()

    @Test
    fun `the pages both phones have come in the same order in both apps`() {
        val iphone = File("../../ios/js/app.js").readText()
        val names = mapOf("checkins" to "Check-ins", "ownpc" to "Arty's PC")
        val theirs = Regex("""page\("(\w+)", ("[^"]+"|\w+)\)""").findAll(iphone).map { found -> names[found.groupValues[1]] ?: found.groupValues[2].trim('"') }.toList()
        val shared = labels().filter { it in theirs }
        assertEquals(9, shared.size)
        assertEquals(theirs.filter { it in shared }, shared)
    }

    @Test
    fun `the README names the pages in the order they have`() {
        val named = Regex("""\*\*([^*]+)\*\* \(under More\)""").findAll(File("../README.md").readText()).map { it.groupValues[1] }.toList()
        assertEquals(labels().filter { it in named }, named)
        assertTrue("Work other apps" in named)
    }

    @Test
    fun `no page is there twice, and each one is shown`() {
        assertEquals(labels().distinct(), labels())
        val shown = Regex("""\n {20}Tab\.(\w+) -> """).findAll(main).map { it.groupValues[1] }.toList()
        assertEquals(Tab.entries.map { it.name }.toSet(), shown.toSet())
        assertEquals(shown.distinct(), shown)
        val screens = Regex("""\n {20}Tab\.\w+ -> (\w+)\(""").findAll(main).map { it.groupValues[1] }.toList()
        assertEquals(screens.distinct(), screens)
    }

    @Test
    fun `back goes from every page under More to More, and a page's own step back comes first`() {
        val back = main.indexOf("BackHandler(enabled = !tab.inBar) { tab = Tab.More }")
        assertTrue(back in 0..main.indexOf("Crossfade(tab"))
        val settings = File("src/main/kotlin/app/arty/ui/SettingsScreen.kt").readText()
        assertTrue("BackHandler(enabled = place != SettingsPlace.Home, onBack = settings::openHome)" in settings)
        assertFalse("BackHandler" in File("src/main/kotlin/app/arty/ui/ScreenSettings.kt").readText())
    }
}
