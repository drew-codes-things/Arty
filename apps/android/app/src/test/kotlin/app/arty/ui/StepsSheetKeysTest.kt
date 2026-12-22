package app.arty.ui

import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class StepsSheetKeysTest {
    @Test
    fun `letting go of Escape closes the sheet and other keys do not`() {
        assertTrue(closesTheSheet(Key.Escape, KeyEventType.KeyUp))
        assertFalse(closesTheSheet(Key.Escape, KeyEventType.KeyDown))
        assertFalse(closesTheSheet(Key.Enter, KeyEventType.KeyUp))
    }
}
