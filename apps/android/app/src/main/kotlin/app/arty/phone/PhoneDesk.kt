package app.arty.phone

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import app.arty.core.PhoneAction
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

interface PhoneWays {
    fun mayReadContacts(): Boolean
    fun isCameraOn(): Boolean
    fun askForContacts()
    fun find(who: String): List<Contact>
    fun open(action: PhoneAction, number: String): Boolean
    fun say(notice: String)
}

class PhoneDesk(private val requests: PhoneRequests, private val ways: PhoneWays, private val scope: CoroutineScope, private val limitMs: Long = CONTACTS_LIMIT_MS) {
    private var offered by mutableStateOf<Pair<PhoneAction, List<Contact>>?>(null)
    private var lookingUp: Job? = null

    val choices: List<Contact> get() = offered?.takeIf { it.first == requests.request }?.second.orEmpty()

    fun start() {
        lookingUp?.cancel()
        val action = requests.request
        if (action == null) requests.isAskingForContacts = false
        if (action == null) return
        val isAllowed = ways.mayReadContacts()
        when {
            action.kind == PhoneAction.TEXT && !isAllowed && !ways.isCameraOn() -> askOnceForContacts()
            action.needsAllowCard -> requests.showCard(action)
            isAllowed || looksLikeNumber(action.who) -> resolve(action)
            else -> askOnceForContacts()
        }
    }

    fun contactsAnswered(isGranted: Boolean) {
        requests.isAskingForContacts = false
        val action = requests.request ?: return
        if (action.needsAllowCard) return requests.showCard(action)
        if (!isGranted) ways.say("Without contacts access I can't look up ${action.who}; pick who it's to.")
        resolve(action)
    }

    fun choose(contact: Contact) {
        val action = requests.request ?: return
        offered = null
        go(action, contact)
    }

    fun putAway() {
        offered = null
        requests.handled()
    }

    private fun askOnceForContacts() {
        if (requests.isAskingForContacts) return
        requests.isAskingForContacts = true
        ways.askForContacts()
    }

    private fun resolve(action: PhoneAction) {
        lookingUp?.cancel()
        if (looksLikeNumber(action.who)) return go(action, null)
        lookingUp = scope.launch {
            lookUpCall(action.who, limitMs, offer = { offered = action to it }, call = { contact, why -> go(action, contact, why) }) { ways.find(action.who) }
        }
    }

    private fun go(action: PhoneAction, contact: Contact?, whyNoContact: String = "") {
        requests.handled()
        val number = contact?.number ?: action.who.takeIf(::looksLikeNumber).orEmpty()
        if (!ways.open(action, number)) ways.say("There's no app on this phone for calls.")
        else if (number.isEmpty()) ways.say("$whyNoContact, so pick who it's to.")
    }
}
