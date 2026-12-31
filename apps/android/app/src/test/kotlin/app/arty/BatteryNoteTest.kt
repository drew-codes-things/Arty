package app.arty

import android.content.Intent
import android.os.BatteryManager
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class BatteryNoteTest {
    private class Reading(private val values: Map<String, Int>) : Intent() {
        override fun getIntExtra(name: String?, defaultValue: Int): Int = values[name] ?: defaultValue
    }

    private fun note(status: Int? = null, plugged: Int? = null, level: Int? = 4, scale: Int? = 100): String {
        val given = mapOf(
            BatteryManager.EXTRA_STATUS to status, BatteryManager.EXTRA_PLUGGED to plugged,
            BatteryManager.EXTRA_LEVEL to level, BatteryManager.EXTRA_SCALE to scale,
        )
        return batteryNoteOf(Reading(given.mapNotNull { (name, value) -> value?.let { name to it } }.toMap()))
    }

    @Test
    fun `a slow charge over USB is a charge`() {
        assertEquals("the phone is at 4% battery and charging", note(BatteryManager.BATTERY_STATUS_CHARGING, BatteryManager.BATTERY_PLUGGED_USB))
    }

    @Test
    fun `a phone that runs on its battery is not charging`() {
        for (status in listOf(BatteryManager.BATTERY_STATUS_DISCHARGING, BatteryManager.BATTERY_STATUS_NOT_CHARGING)) {
            assertEquals("the phone is at 4% battery, not charging", note(status, 0))
        }
    }

    @Test
    fun `a plugged in phone is never told as not charging, whatever it is plugged into`() {
        val wires = listOf(
            BatteryManager.BATTERY_PLUGGED_AC, BatteryManager.BATTERY_PLUGGED_USB, BatteryManager.BATTERY_PLUGGED_WIRELESS, BatteryManager.BATTERY_PLUGGED_DOCK,
        )
        for (plugged in wires) {
            assertEquals("the phone is at 80% battery and plugged in", note(BatteryManager.BATTERY_STATUS_NOT_CHARGING, plugged, level = 80))
            assertEquals("the phone is at 4% battery and plugged in", note(BatteryManager.BATTERY_STATUS_DISCHARGING, plugged))
            assertEquals("the phone is at 100% battery and charging", note(BatteryManager.BATTERY_STATUS_FULL, plugged, level = 100))
            assertEquals("the phone is at 4% battery and charging", note(BatteryManager.BATTERY_STATUS_CHARGING, plugged))
        }
    }

    @Test
    fun `a full phone counts as charging only while it is plugged in`() {
        assertEquals("the phone is at 100% battery and charging", note(BatteryManager.BATTERY_STATUS_FULL, BatteryManager.BATTERY_PLUGGED_AC, level = 100))
        assertEquals("the phone is at 100% battery, not charging", note(BatteryManager.BATTERY_STATUS_FULL, 0, level = 100))
    }

    @Test
    fun `a state the phone does not know is not told`() {
        assertEquals("", note(BatteryManager.BATTERY_STATUS_UNKNOWN, 0))
        assertEquals("", note(status = null, plugged = BatteryManager.BATTERY_PLUGGED_USB))
        assertEquals("", note(BatteryManager.BATTERY_STATUS_FULL, plugged = null, level = 100))
        assertEquals("", note(BatteryManager.BATTERY_STATUS_CHARGING, 2, level = null))
        assertEquals("", note(BatteryManager.BATTERY_STATUS_CHARGING, 2, scale = null))
        assertEquals("", batteryNoteOf(null))
    }

    @Test
    fun `the level is counted on the scale the phone gives`() {
        assertEquals("the phone is at 50% battery and charging", note(BatteryManager.BATTERY_STATUS_CHARGING, 2, level = 100, scale = 200))
    }

    @Test
    fun `each message reads the battery anew and never asks whether the level rises`() {
        val model = File("src/main/kotlin/app/arty/ArtyViewModel.kt").readText()
        assertFalse(model.contains("battery.isCharging"))
        assertTrue(model.contains("registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))"))
        assertTrue(model.contains("recent, deviceNote())"))
    }
}
