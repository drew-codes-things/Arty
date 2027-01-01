package app.arty.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import app.arty.core.ArtyException
import app.arty.core.Outbox
import app.arty.core.RemoteEvent
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MessageBox {
    var draft by mutableStateOf("")
        private set
    var isSending by mutableStateOf(false)
        private set
    var problem by mutableStateOf("")
        private set
    private var underWay = ""
    private val awaited = mutableListOf<String>()

    fun edit(typed: String) {
        if (!isSending) draft = typed
    }

    suspend fun send(deliver: suspend (String) -> Unit) {
        val text = draft.trim()
        if (isSending || text.isEmpty()) return
        isSending = true
        underWay = text
        awaited += text
        problem = ""
        var hasArrived = false
        try {
            deliver(text)
            hasArrived = true
        } catch (error: ArtyException) {
            val isUnsure = Outbox.mayHaveArrived(error)
            hasArrived = isUnsure && text !in awaited
            if (!isUnsure) {
                underWay = ""
                awaited.remove(text)
            }
            problem = if (isUnsure) "${error.message.orEmpty()} $MAY_HAVE_ARRIVED" else error.message.orEmpty()
        } finally {
            isSending = false
        }
        if (hasArrived) empty()
    }

    suspend fun sendInBackground(deliver: (String) -> Unit) = send { text -> withContext(Dispatchers.IO) { deliver(text) } }

    fun seen(events: List<RemoteEvent>) {
        val arrived = events.filter { it.type == ARRIVED }.map { it.text.trim() }.filter(awaited::remove)
        val isThisOne = underWay in arrived && underWay !in awaited
        if (isThisOne && !isSending && draft.trim() == underWay) empty()
    }

    private fun empty() {
        draft = ""
        problem = ""
        underWay = ""
    }

    companion object {
        const val MAY_HAVE_ARRIVED = "It may have arrived all the same, so look above before you send it again."
        private const val ARRIVED = "remote_message"
    }
}

class MessageBoxes : ViewModel() {
    private val boxes = mutableMapOf<String, MessageBox>()

    fun of(sessionId: String): MessageBox = boxes.getOrPut(sessionId, ::MessageBox)

    fun send(box: MessageBox, deliver: (String) -> Unit) {
        viewModelScope.launch { box.sendInBackground(deliver) }
    }
}
