package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

class ButtonSignsTest {
    private fun source(path: String) = File("src/main/kotlin/app/arty/$path").readText()

    @Test
    fun `the button that opens the chat's menu shows a menu and not a loudspeaker`() {
        val button = source("ui/ChatScreen.kt").lines().single { "moreMenu = true" in it }
        assertTrue("Icon(ArtyIcons.More, \"Chat options\"" in button)
    }

    @Test
    fun `ArtyBox shows a figure and leaves the brain to Memory`() {
        val main = source("MainActivity.kt")
        assertTrue("ArtyBox(\"ArtyBox\", ArtyIcons.Person, inBar = false)" in main)
        assertTrue("Memory(\"Memory\", ArtyIcons.Brain, inBar = false)" in main)
        assertTrue("val Person = lineIcon(\"person\")" in source("ui/ArtyIcons.kt"))
    }
}
