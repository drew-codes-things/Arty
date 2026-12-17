package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class ConfidenceSettingTest {
    @Test
    fun `the percentage runs from 50 to 95 in steps of 5 and starts at 80`() {
        assertEquals(listOf(50, 55, 60, 65, 70, 75, 80, 85, 90, 95), ConfidenceSetting.PERCENT_CHOICES)
        assertEquals(80, ConfidenceSetting.DEFAULT_PERCENT)
    }

    @Test
    fun `a stored percentage comes back as it was saved`() {
        ConfidenceSetting.PERCENT_CHOICES.forEach { assertEquals(it, ConfidenceSetting.storedPercent(it)) }
    }

    @Test
    fun `an unreadable stored percentage falls back to 80`() {
        listOf(0, 49, 81, 96, 100, -5).forEach { assertEquals(80, ConfidenceSetting.storedPercent(it)) }
    }

    @Test
    fun `only a switched-on setting gives a percentage to send`() {
        assertEquals(65, ConfidenceSetting.forTurn(on = true, percent = 65))
        assertEquals(80, ConfidenceSetting.forTurn(on = true, percent = 3))
        assertNull(ConfidenceSetting.forTurn(on = false, percent = 65))
    }

    @Test
    fun `the next percentage steps up by 5 and wraps round to 50`() {
        assertEquals(85, ConfidenceSetting.nextPercent(80))
        assertEquals(50, ConfidenceSetting.nextPercent(95))
        assertEquals(85, ConfidenceSetting.nextPercent(7))
    }
}
