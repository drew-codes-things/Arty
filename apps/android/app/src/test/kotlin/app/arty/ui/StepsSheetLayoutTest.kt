package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertFalse

class StepsSheetLayoutTest {
    private val sheet = File("src/main/kotlin/app/arty/ui/StepsSheet.kt").readText()

    @Test
    fun `a step row is never held to a guessed height that could cut off its last line`() {
        assertFalse("IntrinsicSize" in sheet)
    }
}
