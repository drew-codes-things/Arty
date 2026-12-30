package app.arty

import android.app.Application
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.arty.core.ArtyException
import app.arty.core.OwnPc
import app.arty.core.OwnPcView
import app.arty.core.PcEvent
import app.arty.core.PcSession
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class OwnPcViewModel(application: Application) : AndroidViewModel(application) {
    private val client = newArtyClient(application)
    private val session = PcSession(client)

    var view by mutableStateOf<OwnPcView?>(null); private set
    var picture by mutableStateOf<Bitmap?>(null); private set
    var isWatching by mutableStateOf(false); private set
    var isBusy by mutableStateOf(false); private set
    var problem by mutableStateOf<String?>(null); private set
    var said by mutableStateOf<String?>(null); private set

    val hasIt: Boolean get() = isWatching && view?.isHeldHere == true

    fun saidAloud() {
        said = null
    }

    fun show() {
        session.isWanted = true
        refresh()
    }

    fun refresh() = viewModelScope.launch { readView() }

    private suspend fun readView() {
        problem = try {
            view = withContext(Dispatchers.IO) { client.ownPcView() }
            null
        } catch (error: ArtyException) {
            error.message
        }
    }

    private fun busily(work: suspend () -> Unit) {
        if (isBusy) return
        isBusy = true
        viewModelScope.launch {
            try {
                work()
            } catch (error: ArtyException) {
                said = error.message
                readView()
            } finally {
                isBusy = false
            }
        }
    }

    fun startWatching() = busily {
        withContext(Dispatchers.IO) { session.open() }
        isWatching = session.isOpen
        if (isWatching) watch()
        readView()
    }

    private fun watch() = viewModelScope.launch {
        try {
            withContext(Dispatchers.IO) { session.watch(::showPicture) }
        } catch (error: ArtyException) {
            said = error.message
            readView()
        } finally {
            isWatching = session.isOpen
            if (!isWatching) picture = null
        }
    }

    private fun showPicture(bytes: ByteArray) {
        val shown = BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: return
        viewModelScope.launch(Dispatchers.Main) { if (session.isOpen) picture = shown }
    }

    fun takeOver() = busily {
        withContext(Dispatchers.IO) { session.take { taken -> viewModelScope.launch(Dispatchers.Main) { view = taken } } }
    }

    fun handBack() = busily {
        view = withContext(Dispatchers.IO) {
            letGo()
            client.handBackPc()
        }
        said = OwnPc.HANDED_BACK
    }

    private fun letGo() {
        try {
            session.letGo()
        } catch (error: ArtyException) {
            Log.w(LOG_TAG, "couldn't let go of Arty's PC first (status ${error.status})")
        }
    }

    fun act(event: PcEvent) {
        if (!hasIt) return
        session.add(event)
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { session.sendWaiting() }
            } catch (error: ArtyException) {
                said = error.message
                isWatching = session.isOpen
                if (!isWatching) picture = null
                readView()
            }
        }
    }

    fun leave() {
        session.isWanted = false
        if (!session.isOpen) return
        isWatching = false
        picture = null
        said = OwnPc.LEFT
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { session.leave() }
            } catch (error: ArtyException) {
                Log.w(LOG_TAG, "couldn't say that watching stopped (status ${error.status})")
            }
            readView()
        }
    }

    private companion object {
        const val LOG_TAG = "Arty"
    }
}
