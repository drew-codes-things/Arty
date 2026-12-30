package app.arty

import android.app.Application
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.arty.core.ArtyClient
import app.arty.core.ArtyException
import app.arty.core.ConnectionCard
import app.arty.core.Connections
import app.arty.core.ConnectionsDraft
import app.arty.core.FieldDraft
import app.arty.core.PlacedProblems
import app.arty.core.SettingsForm
import app.arty.core.SettingsGroup
import app.arty.core.SettingsOverview
import app.arty.core.SettingsPages
import app.arty.core.SettingsStep
import app.arty.core.SettingsVersion
import app.arty.core.SettingsYes
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelChildren
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

sealed interface SettingsPlace {
    data object Home : SettingsPlace
    data class Group(val id: String, val label: String) : SettingsPlace
    data object Earlier : SettingsPlace
}

class CardProblem(val uid: String, val message: String)

data class ConnectionTest(val message: String, val questions: List<String> = emptyList(), val isRunning: Boolean = false)

class SettingsViewModel @JvmOverloads constructor(
    application: Application,
    private val newClient: () -> ArtyClient = { newArtyClient(application) },
    private val clockMs: () -> Long = SystemClock::elapsedRealtime,
    ownScope: CoroutineScope? = null,
) : AndroidViewModel(application) {
    private val scope = ownScope ?: viewModelScope
    private var client = newClient()
    private var isKeyed = false
    private var hasTyped = false
    private var touchedAtMs = clockMs()
    private var loading: Job? = null
    private var sends = emptyMap<Long, (SettingsYes?) -> SettingsGroup>()
    private var lostKeys = emptyMap<Long, Map<String, String>>()
    private var newCards = 0

    var place by mutableStateOf<SettingsPlace>(SettingsPlace.Home); private set
    var overview by mutableStateOf<SettingsOverview?>(null); private set
    var needsKey by mutableStateOf(false); private set
    var keyProblem by mutableStateOf<String?>(null); private set
    var isLoading by mutableStateOf(false); private set
    var isSending by mutableStateOf(false); private set
    var problem by mutableStateOf<String?>(null); private set
    var group by mutableStateOf<SettingsGroup?>(null); private set
    var drafts by mutableStateOf<Map<String, FieldDraft>>(emptyMap()); private set
    var placed by mutableStateOf(PlacedProblems()); private set
    var cardProblem by mutableStateOf<CardProblem?>(null); private set
    var tests by mutableStateOf<Map<String, ConnectionTest>>(emptyMap()); private set
    var versions by mutableStateOf<List<SettingsVersion>?>(null); private set
    var steps by mutableStateOf<Map<Long, SettingsStep>>(emptyMap()); private set
    var said by mutableStateOf<String?>(null); private set
    var dropped by mutableStateOf<String?>(null); private set
    var timesDropped by mutableStateOf(0); private set

    fun saidAloud() {
        said = null
    }

    fun show() {
        if (overview == null && !needsKey) openHome()
    }

    fun openHome() {
        moveTo(SettingsPlace.Home)
        if (overview == null) load { overview = away { client.settingsOverview() } }
    }

    fun openGroup(id: String, label: String) {
        dropped = null
        moveTo(SettingsPlace.Group(id, label))
        load { showGroup(away { client.settingsGroup(id) }) }
    }

    fun openEarlier() {
        dropped = null
        moveTo(SettingsPlace.Earlier)
        load { versions = away { client.settingsVersions() } }
    }

    fun openAgain() = when (val now = place) {
        SettingsPlace.Home -> openHome()
        SettingsPlace.Earlier -> openEarlier()
        is SettingsPlace.Group -> openGroup(now.id, now.label)
    }

    private fun moveTo(next: SettingsPlace) {
        touched()
        loading?.cancel()
        isLoading = false
        place = next
        problem = null
        group = null
        drafts = emptyMap()
        versions = null
        clearAnswers()
    }

    private fun clearAnswers() {
        steps = emptyMap()
        sends = emptyMap()
        lostKeys = emptyMap()
        tests = emptyMap()
        placed = PlacedProblems()
        cardProblem = null
    }

    private fun load(work: suspend () -> Unit) {
        isLoading = true
        loading = scope.launch {
            try {
                work()
            } catch (error: ArtyException) {
                needsKey = place == SettingsPlace.Home && SettingsPages.needsOwnKey(error)
                if (!needsKey) problem = error.message
            }
            isLoading = false
        }
    }

    private suspend fun <T> away(work: () -> T): T = withContext(Dispatchers.IO) { work() }

    fun useKey(typed: String) {
        if (isLoading) return
        dropped = null
        keyProblem = null
        load {
            try {
                val keyed = client.withKey(typed)
                overview = away { keyed.settingsOverview() }
                client = keyed
                isKeyed = true
                needsKey = false
            } catch (error: ArtyException) {
                keyProblem = SettingsPages.keyProblem(error)
            }
        }
    }

    private fun showGroup(view: SettingsGroup) {
        clearAnswers()
        group = view
        drafts = SettingsForm.drafts(view)
        hasTyped = false
    }

    fun touched() {
        touchedAtMs = clockMs()
    }

    fun typed() {
        touched()
        hasTyped = true
    }

    suspend fun dropWhenUntouched() {
        while (true) {
            val leftMs = touchedAtMs + SettingsPages.UNTOUCHED_MS - clockMs()
            if (leftMs > 0) {
                delay(leftMs)
                continue
            }
            touched()
            if (dropTyped(SettingsPages.DROPPED_UNTOUCHED)) show()
        }
    }

    fun dropTyped(why: String): Boolean {
        if (!isKeyed && !hasTyped) return false
        val told = if (isSending) "$why ${SettingsPages.WAS_BEING_SENT}" else why
        leave()
        dropped = told
        timesDropped += 1
        return true
    }

    fun change(name: String, draft: FieldDraft) {
        typed()
        drafts = drafts + (name to draft)
    }

    fun addConnection(name: String) {
        val view = group ?: return
        newCards += 1
        changeCards(name) { it + Connections.newCard(view, "new-$newCards") }
    }

    fun changeCard(name: String, card: ConnectionCard) = changeCards(name) { cards -> cards.map { if (it.uid == card.uid) card else it } }

    fun removeCard(name: String, card: ConnectionCard) = changeCards(name) { cards -> cards.filter { it.uid != card.uid } }

    private fun changeCards(name: String, edit: (List<ConnectionCard>) -> List<ConnectionCard>) {
        val now = drafts[name] as? ConnectionsDraft ?: return
        change(name, ConnectionsDraft(edit(now.cards)))
    }

    fun save() {
        val view = group ?: return
        if (isSending || !view.canChange) return
        steps = steps - SAVE
        placed = PlacedProblems()
        cardProblem = drafts.values.filterIsInstance<ConnectionsDraft>().firstNotNullOfOrNull { Connections.ownProblem(it.cards) }
            ?.let { (uid, message) -> CardProblem(uid, message) }
        if (cardProblem != null) return
        val values = SettingsForm.changedValues(view, drafts)
        if (values.isEmpty()) {
            said = SettingsPages.NOTHING_CHANGED
            return
        }
        val keyed = client
        sends = sends + (SAVE to { yes -> keyed.saveSettings(view.id, view.revision, values, yes) })
        carryOut(SAVE, null)
    }

    fun undo(version: Long, lostKey: Pair<String, String>? = null) {
        if (isSending) return
        val keys = lostKeys[version].orEmpty() + listOfNotNull(lostKey)
        val keyed = client
        lostKeys = lostKeys + (version to keys)
        sends = sends + (version to { yes -> keyed.undoSettings(version, keys, yes) })
        carryOut(version, null)
    }

    fun sayYes(id: Long, typedKey: String) {
        val asked = steps[id] as? SettingsStep.AskYes ?: return
        carryOut(id, SettingsYes(asked.sentences, typedKey))
    }

    fun sayNo(id: Long) {
        steps = steps - id
    }

    private fun carryOut(id: Long, yes: SettingsYes?) {
        val send = sends[id] ?: return
        if (isSending) return
        val asker = place
        isSending = true
        scope.launch {
            val step = away { SettingsPages.attempt(yes, send) }
            isSending = false
            if (step is SettingsStep.Done) said = step.group.warning.ifEmpty { if (id == SAVE) SettingsPages.SAVED else SettingsPages.UNDONE }
            if (place == asker) showStep(id, step)
        }
    }

    private fun showStep(id: Long, step: SettingsStep) {
        when {
            step is SettingsStep.Done && id == SAVE -> showGroup(step.group)
            step is SettingsStep.Done -> openEarlier()
            step is SettingsStep.Problems && id == SAVE -> {
                steps = steps - id
                group?.let { placed = SettingsForm.place(it, drafts, step.problems) }
            }
            else -> steps = steps + (id to step)
        }
    }

    fun test(card: ConnectionCard, agreed: List<String> = emptyList()) {
        val id = card.shortName.trim()
        cardProblem = if (id.isEmpty()) CardProblem(card.uid, Connections.NEEDS_SHORT_NAME) else null
        if (id.isEmpty() || tests[card.uid]?.isRunning == true) return
        val keyed = client
        val asker = place
        tests = tests + (card.uid to ConnectionTest(Connections.TESTING, isRunning = true))
        scope.launch {
            val outcome = try {
                ConnectionTest(away { keyed.testConnection(id, Connections.draft(card), agreed) })
            } catch (error: ArtyException) {
                val questions = SettingsPages.questionsIn(error)
                ConnectionTest(if (questions.isEmpty()) error.message.orEmpty() else questions.joinToString(" "), questions)
            }
            if (place == asker) tests = tests + (card.uid to outcome)
        }
    }

    fun leave() {
        scope.coroutineContext.cancelChildren()
        moveTo(SettingsPlace.Home)
        client = newClient()
        isKeyed = false
        hasTyped = false
        dropped = null
        overview = null
        needsKey = false
        keyProblem = null
        isSending = false
    }

    companion object {
        const val SAVE = -1L
    }
}
