package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class FloatingMenuTest {
    private fun hangsFrom(selectionBottom: Int, signBottom: Int = 200, screenBottom: Int = 1_000) =
        FloatingMenu.hangsFrom(selectionBottom, signBottom, screenBottom, height = 128)

    @Test
    fun `a text menu hangs below what is selected`() = assertEquals(500, hangsFrom(selectionBottom = 500))

    @Test
    fun `it never starts on the sign`() = assertEquals(200, hangsFrom(selectionBottom = 40))

    @Test
    fun `it stays on the screen for a selection at the bottom`() = assertEquals(872, hangsFrom(selectionBottom = 990))

    @Test
    fun `without room below the sign there is no place for it`() {
        assertEquals(200, hangsFrom(selectionBottom = 500, screenBottom = 328))
        assertNull(hangsFrom(selectionBottom = 500, screenBottom = 327))
    }
}
