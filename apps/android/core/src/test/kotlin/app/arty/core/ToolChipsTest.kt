package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class ToolChipsTest {
    @Test
    fun `the brain's held markers never show as tools used`() {
        assertEquals(
            listOf("research__web_search", "later_queued"),
            ToolChips.shown(listOf("research__web_search", "confidence_held", "unknowable_held", "later_queued")),
        )
        assertEquals(emptyList(), ToolChips.shown(listOf("unknowable_held")))
    }

    @Test
    fun `the step that only fetches tools is left out of the line`() {
        assertEquals("used email send", ToolChips.usedLine(listOf("use_tools", "email_send")))
        assertEquals("used web search", ToolChips.usedLine(listOf("research__web_search", "use_tools")))
        assertNull(ToolChips.usedLine(listOf("use_tools")))
    }
}
