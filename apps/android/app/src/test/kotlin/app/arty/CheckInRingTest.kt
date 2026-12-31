package app.arty

import android.content.ContextWrapper
import android.content.SharedPreferences
import app.arty.notify.CheckInCalls
import java.io.File
import java.lang.reflect.Proxy
import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class CheckInRingTest {
    private val untouched = object : ContextWrapper(null) {
        override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
            Proxy.newProxyInstance(javaClass.classLoader, arrayOf(SharedPreferences::class.java)) { _, _, asked -> asked[1] } as SharedPreferences
    }

    private val calls = File("src/main/kotlin/app/arty/notify/CheckInCalls.kt").readText()

    private fun bodyOf(function: String) = calls.substringAfter("fun $function(").substringBefore("\n    }\n")

    @Test
    fun `the second of two calls is not told to the server as missed but rung later`() {
        val later = bodyOf("ringLater")
        assertTrue("showPastDue(context, waiting)" in later)
        assertTrue("SystemClock.elapsedRealtime() + CheckIns.LATER_MS, CheckInReceiver.again(context, waiting)" in later)
        assertFalse("stepCheckIn" in later || "waitAsMissed" in later)
        assertTrue("CheckInCalls.ringAgain(context, newArtyClient(context), id, due)" in bodyOf("onReceive"))
        assertTrue("showWaiting(context, id, waiting, seen.isQuietNow, wasPutOff = true)" in bodyOf("ringAgain"))
    }

    @Test
    fun `a phone call that starts during a ring stops it and puts it off`() {
        assertTrue(Regex("""post\(context, waiting\.id, ring\(context, waiting\)\)\s+thread \{ stopForPhoneCall\(""").containsMatchIn(bodyOf("startRinging")))
        val stop = bodyOf("stopForPhoneCall")
        assertTrue("ringTurn.cutShortWhen(waiting.id, { isInPhoneCall(context) || Announcements.isQuiet }" in stop)
        assertTrue("clear(context, cutShort.id)" in stop && "ringLater(context, cutShort)" in stop)
        assertTrue("isInCall = isInArtyCall || isInPhoneCall(context)" in calls)
    }

    @Test
    fun `a check-in that comes while the live camera is on waits without a sound or a banner and rings after it`() {
        val conditions = bodyOf("conditions")
        assertTrue("isInCall = isInArtyCall || isInPhoneCall(context) || Announcements.isQuiet," in conditions)
        assertTrue("wasPutOff = wasPutOff || Announcements.isQuiet," in conditions)
    }

    @Test
    fun `a ring ends by itself, a call with Arty counts as a call, and another ring is looked for`() {
        assertTrue(".setTimeoutAfter(ringMs)" in bodyOf("ring"))
        assertTrue("SystemClock.elapsedRealtime() + ringMs" in bodyOf("ring") && "System.currentTimeMillis() + ringMs" in bodyOf("ring"))
        assertTrue("isInArtyCall = true" in bodyOf("beginArtyCall"))
        assertTrue("isInArtyCall = false" in bodyOf("endArtyCall"))
        assertTrue("isAnotherRinging = id != null && ringTurn.isTakenByAnother(id, SystemClock.elapsedRealtime())" in bodyOf("conditions"))
    }

    @Test
    fun `Arty may not ring a phone where nobody switched it on`() {
        assertFalse(CheckInCalls.isAllowed(untouched))
    }

    @Test
    fun `a ring takes its turn, gives it back, and is cut short when a call with Arty begins`() {
        assertTrue("CheckInNotice.Later -> ringLater(" in bodyOf("showWaiting"))
        assertTrue("ringTurn.isTakenByAnother(" in bodyOf("conditions"))
        assertTrue("ringTurn.begin(waiting, " in bodyOf("ring"))
        assertTrue("ringTurn.end(id)" in bodyOf("clear"))
        assertTrue("ringTurn.cutShort(" in bodyOf("beginArtyCall") && "waitAsMissed(" in bodyOf("beginArtyCall"))
        assertTrue("stepCheckIn(waiting.id, CheckIns.MISSED, waiting.due)" in bodyOf("waitAsMissed"))
        val model = File("src/main/kotlin/app/arty/ArtyViewModel.kt").readText()
        assertTrue("CheckInCalls.beginArtyCall(" in model.substringAfter("fun startCall(").substringBefore("\n    }\n"))
    }
}
