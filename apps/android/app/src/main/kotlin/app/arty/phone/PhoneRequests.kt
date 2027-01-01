package app.arty.phone

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import app.arty.core.PhoneAction

class AllowRequest(val action: PhoneAction) {
    var contact by mutableStateOf<Contact?>(null)
    var app by mutableStateOf<InstalledApp?>(null)
}

class PhoneRequests {
    var request by mutableStateOf<PhoneAction?>(null)
        private set
    var card by mutableStateOf<AllowRequest?>(null)
        private set
    var isAskingForContacts = false
    private var notStarted by mutableStateOf(emptySet<String>())

    val note: String? get() = notStarted.takeIf { it.isNotEmpty() }?.let { "Not started, as this comes first: ${it.joinToString()}. The button for it is under its reply." }

    fun take(action: PhoneAction): String? {
        val isFree = request == null && card == null
        if (isFree) request = action
        if (isFree || action == request || action == card?.action) return null
        notStarted = notStarted + action.buttonLabel
        return note
    }

    fun handled() {
        request = null
        forgetWhenFree()
    }

    fun showCard(action: PhoneAction) {
        card = AllowRequest(action)
        handled()
    }

    fun cardDone() {
        card = null
        forgetWhenFree()
    }

    private fun forgetWhenFree() {
        if (request == null && card == null) notStarted = emptySet()
    }
}
