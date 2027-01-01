package app.arty.phone

import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import app.arty.core.AppFacts
import app.arty.core.AppMatch
import app.arty.core.PhoneAction
import app.arty.core.ScreenReading
import app.arty.core.ScreenReadings
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.withTimeoutOrNull

const val LOOKUP_LIMIT_MS = 10_000L
const val CONTACTS_LIMIT_MS = 5_000L

private val lookups = CoroutineScope(SupervisorJob() + Dispatchers.IO)

suspend fun <T> inTime(instead: T, limitMs: Long = LOOKUP_LIMIT_MS, question: () -> T): T {
    val answer = lookups.async {
        try {
            question()
        } catch (error: RuntimeException) {
            Log.w("ArtyLookup", "A question to Android failed", error)
            instead
        }
    }
    return withTimeoutOrNull(limitMs) { listOf(answer.await()) }.orEmpty().ifEmpty { listOf(instead) }.single()
}

suspend fun startWork(lookUp: () -> AppFacts, isStillOpen: () -> Boolean, limitMs: Long = LOOKUP_LIMIT_MS, begin: (AppFacts) -> String?): String? {
    val facts = inTime(null, limitMs, lookUp)
    if (!isStillOpen()) return null
    return if (facts == null) ScreenCard.NOT_CHECKED else begin(facts)
}

suspend fun lookUpCall(who: String, limitMs: Long, offer: (List<Contact>) -> Unit, call: (Contact?, String) -> Unit, find: () -> List<Contact>) {
    val matches = inTime(null, limitMs, find)
    when {
        matches == null -> call(null, "I couldn't look up $who in time")
        matches.isEmpty() -> call(null, "I couldn't find $who in your contacts")
        matches.size == 1 || matches.first().name.equals(who, ignoreCase = true) -> call(matches.first(), "")
        else -> offer(matches)
    }
}

interface CardQuestions {
    fun installed(): List<InstalledApp>
    fun whyNot(app: InstalledApp?): String?
}

class ScreenCard(private val action: PhoneAction, val reading: ScreenReading?, private val questions: CardQuestions, private val limitMs: Long = LOOKUP_LIMIT_MS,
                 private val chosenBefore: InstalledApp? = null) {
    val wantedApp = action.screen?.app ?: action.app
    val isOutOfDate = action.screen?.steps.orEmpty().isNotEmpty() && reading == null
    val whatIsOpen = reading?.let { it.screen.nameOfWhatIsOpen(it.app) }
    var apps by mutableStateOf<List<InstalledApp>?>(null)
        private set
    var app by mutableStateOf<InstalledApp?>(null)
        private set
    var whyNot by mutableStateOf(LOOKING.takeIf { action.kind == PhoneAction.SCREEN })
        private set
    var starting by mutableStateOf<InstalledApp?>(null)
        private set
    private var hasFoundNoAnswer by mutableStateOf(false)
    var isOpen = true
        private set

    val mayBeAllowed: Boolean get() = app != null && whyNot == null && starting == null

    val note: String? get() = starting?.let { "Checking ${it.label} once more before it opens..." } ?: NOT_CHECKED.takeIf { hasFoundNoAnswer } ?: whyNot

    suspend fun findApps() {
        if (wantedApp.isEmpty()) return
        val installed = inTime(null, limitMs, questions::installed)
        hasFoundNoAnswer = installed == null
        if (installed == null) return
        val found = AppMatch.rank(wantedApp, installed.map { it.label }).mapNotNull { label -> installed.firstOrNull { it.label == label } }
            .filter { reading == null || it.packageName == reading.app.packageName }
        apps = found
        (found.singleOrNull() ?: found.firstOrNull { it == chosenBefore })?.let(::choose)
    }

    fun choose(found: InstalledApp) {
        if (starting != null || found == app) return
        app = found
        whyNot = LOOKING.takeIf { action.kind == PhoneAction.SCREEN }
    }

    suspend fun check() {
        val asked = app
        val answer = when {
            action.kind != PhoneAction.SCREEN -> null
            isOutOfDate -> ScreenReadings.OUT_OF_DATE
            else -> inTime(NOT_CHECKED, limitMs) { questions.whyNot(asked) } ?: ScreenReadings.NAMELESS.takeIf { isNameless }
        }
        if (app == asked) whyNot = answer
    }

    fun allow() {
        if (mayBeAllowed) starting = app
    }

    fun close() {
        isOpen = false
    }

    private val isNameless get() = whatIsOpen?.isEmpty() == true && action.screen?.steps.orEmpty().any { !it.isAScroll }

    companion object {
        const val LOOKING = "Checking what kind of app this is..."
        const val NOT_CHECKED = "I couldn't check that app in time, so I opened nothing. Please try again."
    }
}
