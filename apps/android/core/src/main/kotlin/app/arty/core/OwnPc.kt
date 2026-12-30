package app.arty.core

import org.json.JSONArray
import org.json.JSONObject

data class OwnPcView(val isEnabled: Boolean, val state: String, val holder: String, val isHere: Boolean) {
    val isHeldHere: Boolean get() = state == OwnPc.HELD && isHere
}

class PcPicture(val bytes: ByteArray, val mark: String)

data class PcEvent(val type: String, val fields: Map<String, Any>) {
    override fun toString(): String = "PcEvent($type)"

    fun toJson(): JSONObject = JSONObject().put("type", type).also { json ->
        fields.forEach { (name, value) -> json.put(name, if (value is List<*>) JSONArray(value) else value) }
    }

    companion object {
        const val MOVE = "move"
        const val UP = "up"

        fun move(x: Double, y: Double) = PcEvent(MOVE, mapOf("x" to x, "y" to y))

        fun press(way: String, button: String, x: Double, y: Double) = PcEvent(way, mapOf("button" to button, "x" to x, "y" to y))

        fun scroll(direction: String, amount: Int, x: Double, y: Double) =
            PcEvent("scroll", mapOf("direction" to direction, "amount" to amount, "x" to x, "y" to y))

        fun keys(vararg names: String) = PcEvent("key", mapOf("keys" to names.toList()))

        fun text(text: String) = PcEvent("text", mapOf("text" to text))

        fun share(place: Float, length: Int): Double = if (length <= 0) 0.0 else (place.toDouble() / length).coerceIn(0.0, 1.0)
    }
}

object PcKeys {
    private val PLAIN_KEY = Regex("[a-z0-9]")

    fun event(name: String?, character: Char?, isCtrl: Boolean, isAlt: Boolean, isShift: Boolean): PcEvent? {
        val held = listOfNotNull("ctrl".takeIf { isCtrl }, "alt".takeIf { isAlt })
        val withShift = held + listOfNotNull("shift".takeIf { isShift })
        if (name != null) return PcEvent.keys(*(withShift + name).toTypedArray())
        if (held.isEmpty()) return character?.let { PcEvent.text(it.toString()) }
        val key = character?.lowercase()?.takeIf(PLAIN_KEY::matches) ?: return null
        return PcEvent.keys(*(withShift + key).toTypedArray())
    }
}

interface PcCalls {
    fun openPcSession(): String
    fun pcPicture(session: String, after: String): PcPicture?
    fun sendPcInput(session: String, number: Int, events: List<PcEvent>)
    fun stepPc(session: String, step: String): OwnPcView
}

enum class PcButton { Watch, TakeOver, HandBack }

object OwnPc {
    const val TITLE = "Arty's PC"
    const val EXPLAINED = "See Arty's own PC as it is now. Take over when you want to do a step yourself, such as signing in. " +
        "Arty stops before its next step there and waits."
    const val HANDED_BACK = "Arty has its PC back. It looks at the screen first and then carries on."
    const val LEFT = "You left this page, so watching stopped. If you had the PC, Arty is still waiting for you to hand it back."
    const val WHAT_ARTY_SEES = "What you type is not kept and not shown to Arty. What is still on the screen when you hand the PC back " +
        "is what Arty will see, so close anything private first."
    const val SWITCHED_OFF = "This is switched off in Arty's settings (pc_takeover)."
    const val MOST_TEXT = 500
    const val MOST_SCROLL = 10
    const val MOVE_GAP_MS = 60L
    internal const val TAKING = "taking"
    internal const val HELD = "held"
    private const val PAUSED = "paused"
    private const val FREE = "free"

    fun statusLine(view: OwnPcView): String {
        val name = view.holder.ifBlank { "One of your devices" }
        return when (view.state) {
            TAKING -> "$name is taking over Arty's PC. Arty is finishing one step first."
            HELD -> if (view.isHere) "You have Arty's PC. Arty does nothing there until you hand it back."
                else "$name has Arty's PC. Arty does nothing there until it is handed back."
            PAUSED -> "Arty's PC is paused after a takeover. Arty waits until you hand it back."
            else -> if (view.isEnabled) "" else SWITCHED_OFF
        }
    }

    fun buttons(view: OwnPcView?, isWatching: Boolean): Set<PcButton> = setOfNotNull(
        PcButton.Watch.takeIf { !isWatching && view?.isEnabled != false },
        PcButton.TakeOver.takeIf { isWatching && view?.state != HELD },
        PcButton.HandBack.takeIf { view != null && view.state != FREE && (view.state != HELD || view.isHere) },
    )
}

class PcSession(private val calls: PcCalls, private val sleep: (Long) -> Unit = Thread::sleep) {
    @Volatile private var id = ""
    private var mark = ""
    private var number = 0
    private val waiting = ArrayDeque<PcEvent>()
    private var isSending = false

    @Volatile var isWanted = true
    val isOpen: Boolean get() = id.isNotEmpty()

    fun open() {
        val opened = calls.openPcSession()
        mark = ""
        number = 0
        clearWaiting()
        id = opened
        if (!isWanted) leave()
    }

    fun watch(show: (ByteArray) -> Unit) {
        val watched = id
        var failures = 0
        while (isOpen && id == watched) {
            try {
                val picture = calls.pcPicture(watched, mark)
                failures = 0
                if (picture == null || id != watched) continue
                mark = picture.mark
                show(picture.bytes)
            } catch (error: ArtyException) {
                if (id != watched) return
                failures++
                if (error.status in SESSION_IS_OVER || failures >= MOST_FAILURES) {
                    id = ""
                    throw error
                }
                sleep(RETRY_MS)
            }
        }
    }

    fun take(tell: (OwnPcView) -> Unit) {
        while (isOpen) {
            val view = calls.stepPc(id, TAKE)
            tell(view)
            if (view.state != OwnPc.TAKING) return
            sleep(RETRY_MS)
        }
    }

    @Synchronized
    fun add(event: PcEvent) {
        if (event.type == PcEvent.MOVE && waiting.lastOrNull()?.type == PcEvent.MOVE) waiting.removeLast()
        waiting.addLast(event)
    }

    fun sendWaiting() {
        if (!startSending()) return
        while (true) {
            val session = id
            val events = nextBatch() ?: return
            try {
                send(session, ++number, events)
            } catch (error: ArtyException) {
                letButtonsUp(session, events)
                if (!hasMovedOnFrom(session)) throw error
            }
        }
    }

    private fun letButtonsUp(session: String, failed: List<PcEvent>) {
        var ups = nextUps(session, failed)
        var failures = 0
        while (ups.isNotEmpty()) {
            val status = statusOfSending(session, ups)
            if (status == null || status == NOT_HELD) {
                ups = nextUps(session, emptyList())
                failures = 0
                continue
            }
            failures++
            if (status in SESSION_IS_OVER || failures >= MOST_FAILURES) return endSession(session)
            sleep(RETRY_MS)
            ups = nextUps(session, ups)
        }
    }

    private fun statusOfSending(session: String, events: List<PcEvent>): Int? = try {
        calls.sendPcInput(session, ++number, events)
        null
    } catch (error: ArtyException) {
        error.status
    }

    @Synchronized
    private fun nextUps(session: String, failed: List<PcEvent>): List<PcEvent> {
        if (id != session) return emptyList()
        val ups = (failed + waiting).filter { it.type == PcEvent.UP }
        waiting.clear()
        isSending = ups.isNotEmpty()
        return ups.associateBy { it.fields["button"] }.values.toList()
    }

    private fun endSession(session: String) {
        if (id == session) id = ""
    }

    @Synchronized
    private fun hasMovedOnFrom(session: String): Boolean {
        if (id == session) return false
        if (isOpen) return true
        waiting.clear()
        isSending = false
        return false
    }

    @Synchronized
    private fun startSending(): Boolean = !isSending.also { isSending = true }

    @Synchronized
    private fun nextBatch(): List<PcEvent>? {
        if (!isOpen || waiting.isEmpty()) {
            isSending = false
            return null
        }
        return List(minOf(MOST_EVENTS, waiting.size)) { waiting.removeFirst() }
    }

    @Synchronized
    private fun clearWaiting() = waiting.clear()

    private fun send(session: String, batch: Int, events: List<PcEvent>) {
        try {
            calls.sendPcInput(session, batch, events)
        } catch (error: ArtyException) {
            if (error.status != NO_CONNECTION) throw error
            calls.sendPcInput(session, batch, events)
        }
    }

    fun letGo() {
        clearWaiting()
        if (isOpen) calls.stepPc(id, RELEASE)
    }

    fun leave() {
        val left = id.ifEmpty { return }
        id = ""
        clearWaiting()
        calls.stepPc(left, LEAVE)
    }

    private companion object {
        const val TAKE = "take"
        const val RELEASE = "release"
        const val LEAVE = "leave"
        const val NO_CONNECTION = 0
        const val NOT_HELD = 409
        const val RETRY_MS = 1_000L
        const val MOST_FAILURES = 5
        const val MOST_EVENTS = 40
        val SESSION_IS_OVER = setOf(401, 403, 410)
    }
}
