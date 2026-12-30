package app.arty.core

import java.security.SecureRandom

data class ScreenReading(val number: Long, val chatId: String, val app: AppFacts, val screen: ScreenSeen, val readAtMs: Long)

class CardInUse(val shownBefore: ScreenSeen?)

class ScreenReadings(private var lastNumber: Long = SecureRandom().nextLong() and FIRST_NUMBERS) {
    private var latest: ScreenReading? = null
    private var note: Pair<String, String>? = null

    fun keep(report: ScreenReport, chatId: String, nowMs: Long): ScreenReading? {
        latest = report.shown?.let { ScreenReading(++lastNumber, chatId, report.app, it, nowMs) }
        return latest
    }

    fun of(plan: ScreenPlan, chatId: String, nowMs: Long): ScreenReading? =
        latest?.takeIf { it.number == plan.reading && it.chatId == chatId && nowMs - it.readAtMs < MAX_AGE_MS }

    fun useUp(plan: ScreenPlan, chatId: String, nowMs: Long): ScreenReading? = of(plan, chatId, nowMs).also { latest = null }

    fun useFor(plan: ScreenPlan, packageName: String, chatId: String, nowMs: Long): CardInUse? {
        val reading = useUp(plan, chatId, nowMs)?.takeIf { it.app.packageName == packageName }
        return if (plan.steps.isNotEmpty() && reading == null) null else CardInUse(reading?.screen)
    }

    fun keepNote(turnId: String, words: String) {
        note = turnId to words
    }

    fun noteOf(turnId: String?): String = note?.takeIf { it.first == turnId }?.second.orEmpty()

    fun forget() {
        latest = null
        note = null
    }

    companion object {
        const val NAMELESS = "This screen doesn't say what is open, so I can't tell whether it is the right one. Please do that step yourself."
        const val OUT_OF_DATE = "This card is out of date. Arty has to look at the screen again first."
        const val LOOK_AGAIN = "Look again"
        const val MAX_AGE_MS = 5 * 60_000L
        private const val FIRST_NUMBERS = 0xFF_FFFF_FFFFL

        fun askToLookAgain(app: String): String = "The card for $app was out of date, so nothing was pressed. Please look at its screen again and make a new card."
    }
}
