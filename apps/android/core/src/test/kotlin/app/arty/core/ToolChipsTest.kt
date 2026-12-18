package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals

class ToolChipsTest {
    @Test
    fun `the brain's held markers never show as tools used`() {
        assertEquals(
            listOf("research__web_search", "later_queued"),
            ToolChips.shown(listOf("research__web_search", "confidence_held", "unknowable_held", "later_queued")),
        )
        assertEquals(emptyList(), ToolChips.shown(listOf("unknowable_held")))
    }
}
