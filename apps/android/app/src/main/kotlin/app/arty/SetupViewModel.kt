package app.arty

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import app.arty.core.ArtyConfig

class SetupViewModel : ViewModel() {
    private var isFilled = false

    var address by mutableStateOf("")
    var apiKey by mutableStateOf("")
    var behindAccess by mutableStateOf(false)
    var clientId by mutableStateOf("")
    var clientSecret by mutableStateOf("")
    var problem by mutableStateOf<String?>(null)
    var cameFromScan by mutableStateOf(false)
    var typingIn by mutableStateOf(false)
    var showingHelp by mutableStateOf(false)

    fun fillOnce(existing: ArtyConfig?, notice: String?) {
        if (isFilled) return
        isFilled = true
        address = existing?.baseUrl.orEmpty()
        apiKey = existing?.apiKey.orEmpty()
        clientId = existing?.accessClientId.orEmpty()
        clientSecret = existing?.accessClientSecret.orEmpty()
        behindAccess = clientId.isNotEmpty()
        problem = notice
        typingIn = existing != null
    }
}
