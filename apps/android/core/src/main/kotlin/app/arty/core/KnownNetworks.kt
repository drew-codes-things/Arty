package app.arty.core

import java.net.HttpURLConnection

class UnreadableNetworks

object KnownNetworks {
    const val CHANGED = "The network changed before this was sent. Try again."
    const val UNREADABLE = "This phone doesn't tell Arty which networks it is on, so nothing was sent to its http address. Restart the phone, or use Arty's https address in Brain connection."
    const val TOO_LONG = "This is too long to be sent safely to Arty's http address, so nothing was sent. Use Arty's https address in Brain connection."

    fun refuseUnlessSame(proven: Any?, now: Any?) {
        if (proven is UnreadableNetworks || now is UnreadableNetworks) throw ArtyException(0, UNREADABLE, neverSent = true)
        if (proven != now) throw ArtyException(0, CHANGED, neverSent = true)
    }

    fun useOnlyOnce(connection: HttpURLConnection) = connection.setRequestProperty("Connection", "close")
}
