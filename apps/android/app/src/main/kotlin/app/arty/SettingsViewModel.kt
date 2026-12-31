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
import app.arty.core.EngineModels
import app.arty.core.ExtraRuntime
import app.arty.core.ExtraRuntimes
import app.arty.core.FieldDraft
import app.arty.core.ModelDownload
import app.arty.core.OnlineModel
import app.arty.core.OnlineTrust
import app.arty.core.Outbox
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
    data object Trust : SettingsPlace
    data object Shelf : SettingsPlace
    data class Extras(val model: String) : SettingsPlace
}

class CardProblem(val uid: String, val message: String)

data class ConnectionTest(val message: String, val questions: List<String> = emptyList(), val isRunning: Boolean = false)

private data class RowSubject(val kind: String, val name: String)

class SettingsViewModel @JvmOverloads constructor(
    application: Application,
    private val newClient: () -> ArtyClient = { newArtyClient(application) },
    private val clockMs: () -> Long = SystemClock::elapsedRealtime,
    ownScope: CoroutineScope? = null,
    private val lookAgainMs: Long = EngineModels.LOOK_AGAIN_MS,
) : AndroidViewModel(application) {
    private val scope = ownScope ?: viewModelScope
    private var client = newClient()
    private var isKeyed = false
    private var hasTyped = false
    private var touchedAtMs = clockMs()
    private var loading: Job? = null
    private var sends = emptyMap<Any, (SettingsYes?) -> SettingsStep>()
    private var lostKeys = emptyMap<Long, Map<String, String>>()
    private var newCards = 0
    private var sendingFrom: SettingsPlace = SettingsPlace.Home
    private var visit = 0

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
    var onlineModels by mutableStateOf<List<OnlineModel>?>(null); private set
    var extras by mutableStateOf<ExtraRuntimes?>(null); private set
    var shelf by mutableStateOf<EngineModels?>(null); private set
    var modelDownload by mutableStateOf<ModelDownload?>(null); private set
    var isDownloadOutOfSight by mutableStateOf(false); private set
    private var stepsBySubject by mutableStateOf<Map<Any, SettingsStep>>(emptyMap())
    val steps: Map<Long, SettingsStep>
        get() = stepsBySubject.mapNotNull { (subject, step) -> placeOf(subject)?.let { it to step } }.toMap()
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

    fun openTrust() {
        dropped = null
        moveTo(SettingsPlace.Trust)
        load { onlineModels = away { client.onlineModels() } }
    }

    fun openShelf() {
        dropped = null
        moveTo(SettingsPlace.Shelf)
        load { showShelf() }
    }

    private suspend fun showShelf() {
        val found = away { client.engineModels() }
        shelf = found
        modelDownload = found.downloading
        isDownloadOutOfSight = false
    }

    suspend fun followDownload() {
        while (modelDownload != null) {
            delay(lookAgainMs)
            val followed = shelf ?: return
            val now = try {
                away { client.modelDownload() }
            } catch (_: ArtyException) {
                isDownloadOutOfSight = shelf === followed
                continue
            }
            if (shelf !== followed) return
            isDownloadOutOfSight = false
            modelDownload = now
            if (now == null) load {
                showShelf()
                clearAnswers()
            }
        }
    }

    fun openExtras(model: String = "") = showExtras(model) { client.extraRuntimes(model) }

    fun checkExtras(model: String) = showExtras(model) { client.checkExtraRuntimes(model) }

    private fun showExtras(model: String, look: () -> ExtraRuntimes) {
        dropped = null
        moveTo(SettingsPlace.Extras(model))
        load { extras = away(look) }
    }

    fun openAgain() = when (val now = place) {
        SettingsPlace.Home -> openHome()
        SettingsPlace.Earlier -> openEarlier()
        SettingsPlace.Trust -> openTrust()
        SettingsPlace.Shelf -> openShelf()
        is SettingsPlace.Extras -> openExtras(now.model)
        is SettingsPlace.Group -> openGroup(now.id, now.label)
    }

    private fun moveTo(next: SettingsPlace) {
        touched()
        loading?.cancel()
        isLoading = false
        visit += 1
        place = next
        problem = null
        group = null
        drafts = emptyMap()
        versions = null
        onlineModels = null
        extras = null
        shelf = null
        modelDownload = null
        isDownloadOutOfSight = false
        clearAnswers()
    }

    private fun clearAnswers() {
        stepsBySubject = emptyMap()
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
        dropped = listOfNotNull(why, leave()).joinToString(" ")
        timesDropped += 1
        return true
    }

    private fun wasBeingSent(): String = when (sendingFrom) {
        SettingsPlace.Trust, SettingsPlace.Shelf, is SettingsPlace.Extras -> SettingsPages.WAS_BEING_SENT_THERE
        else -> SettingsPages.WAS_BEING_SENT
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
        stepsBySubject = stepsBySubject - SAVE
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
        sends = sends + (SAVE to { yes -> SettingsStep.Done(keyed.saveSettings(view.id, view.revision, values, yes)) })
        carryOut(SAVE, null)
    }

    fun undo(version: Long, lostKey: Pair<String, String>? = null) {
        if (isSending) return
        val keys = lostKeys[version].orEmpty() + listOfNotNull(lostKey)
        val keyed = client
        lostKeys = lostKeys + (version to keys)
        sends = sends + (version to { yes -> SettingsStep.Done(keyed.undoSettings(version, keys, yes)) })
        carryOut(version, null)
    }

    fun trust(model: OnlineModel, isTrusted: Boolean) {
        val keyed = client
        start(subjectOf(model)) { yes ->
            keyed.trustOnlineModel(model, isTrusted, yes)
            SettingsStep.Carried(OnlineTrust.changed(isTrusted))
        }
    }

    fun installRuntime(runtime: ExtraRuntime) {
        val keyed = client
        start(subjectOf(runtime)) { yes ->
            keyed.installExtraRuntime(runtime.id, yes?.agree)
            SettingsStep.Carried(null)
        }
    }

    fun useRuntime(runtime: ExtraRuntime, model: String, label: String) {
        val keyed = client
        start(subjectOf(runtime)) {
            keyed.useExtraRuntime(runtime.id, model)
            SettingsStep.Carried(ExtraRuntimes.runsOn(label, runtime.name))
        }
    }

    fun useNormalRuntime(model: String, label: String) {
        val keyed = client
        start(NORMAL) {
            keyed.useNormalRuntime(model)
            SettingsStep.Carried(ExtraRuntimes.runsOn(label, "the normal runtime"))
        }
    }

    fun downloadModel(name: String) = changeModel(RowSubject("offer", name), "download", name, null)

    fun removeModel(name: String) = changeModel(RowSubject("model", name), "remove", name, EngineModels.REMOVED)

    fun chooseCard(name: String, card: String) {
        val keyed = client
        changeShelf(RowSubject("card", name)) { yes -> keyed.changeEngineModel("choose_card", name, yes?.agree, card).ifEmpty { EngineModels.CARD_CHANGED } }
    }

    fun cancelDownload(name: String) = changeModel(NORMAL, "cancel", name, null, isDoneAtOnce = true)

    fun offerStep(row: Int): Long = rowStep(shelf?.models.orEmpty().size + row)

    fun cardStep(row: Int): Long = offerStep(shelf?.offers.orEmpty().size + row)

    private fun changeModel(subject: Any, action: String, name: String, words: String?, isDoneAtOnce: Boolean = false) {
        val keyed = client
        changeShelf(subject, isDoneAtOnce) { yes ->
            keyed.changeEngineModel(action, name, yes?.agree)
            words
        }
    }

    private fun changeShelf(subject: Any, isDoneAtOnce: Boolean = false, send: (SettingsYes?) -> String?) = start(subject) { yes ->
        val words = try {
            send(yes)
        } catch (error: ArtyException) {
            if (yes == null && !isDoneAtOnce) throw error
            if (error.neverSent) throw ArtyException(error.status, "${EngineModels.NOT_SENT} ${error.message}", neverSent = true)
            if (!isAnswerLost(error)) throw error
            EngineModels.MAY_HAVE_WORKED
        }
        SettingsStep.Carried(words)
    }

    private fun isAnswerLost(error: ArtyException) =
        error.status == ArtyClient.UNREADABLE_REPLY || Outbox.mayHaveArrived(error) || error.status == BARE_SERVER_ERROR && !error.fromBrain

    private fun rowSubjects(): List<RowSubject> =
        onlineModels.orEmpty().map(::subjectOf) + extras?.runtimes.orEmpty().map(::subjectOf) +
            shelf?.models.orEmpty().map { RowSubject("model", it.name) } + shelf?.offers.orEmpty().map { RowSubject("offer", it.name) } +
            shelf?.models.orEmpty().map { RowSubject("card", it.name) }

    private fun subjectOf(model: OnlineModel) = RowSubject(model.provider, model.model)

    private fun subjectOf(runtime: ExtraRuntime) = RowSubject("runtime", runtime.id)

    private fun placeOf(subject: Any): Long? =
        if (subject is RowSubject) rowSubjects().indexOf(subject).takeIf { it >= 0 }?.let { rowStep(it) } else subject as? Long

    private fun subjectAt(id: Long): Any = stepsBySubject.keys.firstOrNull { placeOf(it) == id } ?: id

    private fun start(subject: Any, send: (SettingsYes?) -> SettingsStep) {
        if (isSending) return
        stepsBySubject = stepsBySubject - subject
        sends = sends + (subject to send)
        carryOut(subject, null)
    }

    fun sayYes(id: Long, typedKey: String) {
        val asked = steps[id] as? SettingsStep.AskYes ?: return
        carryOut(subjectAt(id), SettingsYes(asked.sentences, typedKey, asked.agree))
    }

    fun sayNo(id: Long) {
        stepsBySubject = stepsBySubject - subjectAt(id)
    }

    private fun carryOut(subject: Any, yes: SettingsYes?) {
        val send = sends[subject] ?: return
        if (isSending) return
        val asker = place
        val askedOnVisit = visit
        sendingFrom = asker
        isSending = true
        scope.launch {
            val step = away { SettingsPages.attempt(yes, send) }
            isSending = false
            if (step is SettingsStep.Done) said = step.group.warning.ifEmpty { if (subject == SAVE) SettingsPages.SAVED else SettingsPages.UNDONE }
            if (step is SettingsStep.Carried) said = step.words
            val wasLeft = place != asker || subject == SAVE && visit != askedOnVisit
            val toldAfterLeaving = if (wasLeft) SettingsPages.afterLeaving(step) else null
            if (toldAfterLeaving != null) said = toldAfterLeaving
            if (toldAfterLeaving != null || place != asker) return@launch
            sends = sends + (subject to send)
            showStep(subject, step)
        }
    }

    private fun showStep(subject: Any, step: SettingsStep) {
        when {
            step is SettingsStep.Done && subject == SAVE -> showGroup(step.group)
            step is SettingsStep.Done -> openEarlier()
            step is SettingsStep.Carried -> openAgain()
            step is SettingsStep.Problems && subject == SAVE -> {
                stepsBySubject = stepsBySubject - subject
                group?.let { placed = SettingsForm.place(it, drafts, step.problems) }
            }
            else -> stepsBySubject = stepsBySubject + (subject to step)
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

    fun leave(): String? {
        val unseen = if (isSending) wasBeingSent() else null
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
        return unseen
    }

    companion object {
        const val SAVE = -1L
        const val NORMAL = -2L
        private const val BARE_SERVER_ERROR = 500
        private const val FIRST_ROW = -3L

        fun rowStep(row: Int): Long = FIRST_ROW - row
    }
}
