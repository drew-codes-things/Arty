package app.arty.ui

import androidx.compose.ui.text.AnnotatedString
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class PrivatePagesTest {
    private val sources = File("src/main/kotlin/app/arty")
    private val page = File(sources, "ui/SettingsScreen.kt").readText()
    private val connections = File(sources, "ui/ConnectionFields.kt").readText()

    private val pc = File(sources, "ui/OwnPcScreen.kt").readText()

    private fun shown(isSecret: Boolean) = shownAs(isSecret).filter(AnnotatedString("X-Key: abc")).text.text

    private fun fieldLine(source: String, start: String) = source.lines().single { it.trim().startsWith("TextLine($start") }

    @Test
    fun `a secret field shows dots and another one its text`() {
        assertEquals("\u2022".repeat(10), shown(isSecret = true))
        assertEquals("X-Key: abc", shown(isSecret = false))
        assertTrue(File(sources, "ui/SettingsFields.kt").readText().contains("visualTransformation = shownAs(isSecret)"))
    }

    @Test
    fun `every key and the secret headers are typed into a secret field`() {
        assertTrue("isSecret = true" in fieldLine(connections, "\"Key\""))
        assertTrue("isSecret = true" in fieldLine(connections, "\"Extra headers\""))
        assertTrue("isSecret = true" in fieldLine(page, "label, typed"))
    }

    @Test
    fun `the settings and the connection page stay out of screenshots`() {
        assertTrue("    HiddenFromScreenshots()\n" in page.substringAfter("fun SettingsScreen("))
        assertTrue("addFlags(WindowManager.LayoutParams.FLAG_SECURE)" in File(sources, "ui/Private.kt").readText())
        assertTrue("window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)" in File(sources, "SetupActivity.kt").readText())
    }

    @Test
    fun `the settings page drops what was typed when Arty leaves the front and when nothing is touched`() {
        assertTrue(Regex("""ON_STOP\) \{\s+if \(activity\?\.isChangingConfigurations != true\) settings\.dropTyped\(""").containsMatchIn(page))
        assertTrue("LaunchedEffect(Unit) { settings.dropWhenUntouched() }" in page)
        assertTrue("onEveryTouch(settings::touched)" in page)
        assertTrue("key(place, settings.timesDropped)" in page)
        assertTrue("settings.dropped?.let { AlertLine(it) }" in page)
        assertFalse("rememberSaveable" in page)
    }

    @Test
    fun `the settings page loads again on return and notes a key that is only half typed`() {
        assertTrue("LifecycleEventEffect(Lifecycle.Event.ON_START) { settings.show() }" in page)
        val form = page.substringAfter("private fun KeyForm(").substringBefore("\n}\n")
        assertTrue(Regex("""typed = text\s+onTyping\(\)""").containsMatchIn(form))
        assertTrue("TextLine(label, typed, type, " in form)
        assertEquals(3, Regex("""settings::typed\b""").findAll(page).count())
    }

    @Test
    fun `the protection is given back only when the page goes`() {
        val hidden = File(sources, "ui/Private.kt").readText().substringAfter("fun HiddenFromScreenshots()").substringBefore("\n}\n")
        assertTrue(Regex("""window\?\.let\(privatePages::show\)\s+onDispose \{ window\?\.let\(privatePages::leave\) }""").containsMatchIn(hidden))
        assertEquals(1, Regex("privatePages::leave").findAll(hidden).count())
    }

    @Test
    fun `the page of Arty's PC stays out of screenshots too, and the text for it goes when Arty leaves the front`() {
        assertTrue("    HiddenFromScreenshots()\n" in pc.substringAfter("fun OwnPcScreen(").substringBefore("\n}\n"))
        assertTrue(Regex("""LifecycleStartEffect\(Unit\) \{\s+onStopOrDispose \{ typed = "" }""").containsMatchIn(pc.substringAfter("private fun Hands(")))
        assertFalse("rememberSaveable" in pc)
    }

    @Test
    fun `protection lasts until the last private page is gone, also while one fades into another`() {
        val told = mutableListOf<String>()
        val pages = PrivatePages<String>({ told += "protect $it" }, { told += "open $it" })
        pages.show("window")
        pages.show("window")
        pages.leave("window")
        assertEquals(listOf("protect window", "protect window"), told)
        pages.leave("window")
        assertEquals("open window", told.last())
        pages.show("window")
        assertEquals("protect window", told.last())
    }

    @Test
    fun `no page with a secret field hands anything to Android's saved state`() {
        val secretField = Regex("""isSecret = true|secret = true|KeyboardType\.Password""")
        val withSecrets = sources.walkTopDown().filter { it.extension == "kt" }.map { it.name to it.readText() }.filter { secretField.containsMatchIn(it.second) }.toMap()
        assertEquals(setOf("SetupActivity.kt", "ConnectionFields.kt", "OwnPcScreen.kt", "SettingsFields.kt", "SettingsScreen.kt"), withSecrets.keys)
        assertEquals(emptySet(), withSecrets.filterValues { "rememberSaveable" in it || "SavedState" in it || "onSaveInstanceState" in it }.keys)
    }

    @Test
    fun `the page of Arty's PC gives it up when it is left or Arty leaves the front`() {
        assertTrue(Regex("""LifecycleStartEffect\(Unit\) \{\s+pc\.show\(\)\s+onStopOrDispose \{ pc\.leave\(\) }""").containsMatchIn(pc))
    }

    @Test
    fun `the page of Arty's PC stops when a button could not be let go`() {
        val act = File(sources, "OwnPcViewModel.kt").readText().substringAfter("fun act(").substringBefore("\n    }\n")
        assertTrue("isWatching = session.isOpen" in act.substringAfter("catch (error: ArtyException)"))
    }
}
