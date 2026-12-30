package app.arty.phone

import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.SharedPreferences
import app.arty.core.AppFacts
import app.arty.core.ScreenField
import app.arty.core.ScreenPlan
import app.arty.core.ScreenReport
import app.arty.core.ScreenSeen
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull

class ScreenForgettingTest {
    private val app = AppFacts("org.example.mail", "Mail")
    private val readings = ScreenSwitch.readings

    private fun planOfAReading(): ScreenPlan {
        val shown = ScreenSeen(setOf(app.packageName), listOf(ScreenField(ScreenField.Role.TEXT, "Garden show")))
        val reading = assertNotNull(readings.keep(ScreenReport(app, 0, 0, null, emptyList(), shown = shown), "chat", 1000))
        val plan = ScreenPlan("Mail", emptyList(), reading.number)
        assertNotNull(readings.of(plan, "chat", 1001))
        return plan
    }

    @Test
    fun `the reading is gone once the service ends`() {
        val plan = planOfAReading()
        ScreenService().onUnbind(null)
        assertNull(readings.of(plan, "chat", 1002))
    }

    @Test
    fun `the reading is gone once the screen goes off, after the run has ended`() {
        val plan = planOfAReading()
        var wasThereForTheRun = false
        ScreenOffReceiver { wasThereForTheRun = readings.of(plan, "chat", 1002) != null }.onReceive(ContextWrapper(null), Intent())
        assertEquals(true, wasThereForTheRun)
        assertNull(readings.of(plan, "chat", 1003))
    }

    @Test
    fun `the reading is gone once the switch goes off, even when Android then fails`() {
        class Failure : RuntimeException()
        val failing = object : ContextWrapper(null) {
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences = throw Failure()
        }
        val plan = planOfAReading()
        assertFailsWith<Failure> { ScreenSwitch.setOn(failing as Context, true) }
        assertNotNull(readings.of(plan, "chat", 1002))
        assertFailsWith<Failure> { ScreenSwitch.setOn(failing, false) }
        assertNull(readings.of(plan, "chat", 1003))
    }
}
