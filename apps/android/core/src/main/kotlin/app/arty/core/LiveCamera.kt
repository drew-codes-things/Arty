package app.arty.core

data class LiveCameraOffer(val isEnabled: Boolean, val minutes: Int, val canLook: Boolean, val goesOnline: Boolean)

data class LiveCameraStart(val session: String, val secondsLeft: Int)

data class LiveCameraAnswer(val secondsLeft: Int, val said: String?, val isTaken: Boolean = false, val isWantedAgain: Boolean = false)

interface LiveCameraBrain {
    fun liveCamera(): LiveCameraOffer
    fun startLiveCamera(chat: String, sending: LiveSending = LiveSending()): LiveCameraStart
    fun showLiveCamera(session: String, chat: String, jpeg: ByteArray, sending: LiveSending = LiveSending()): LiveCameraAnswer
    fun keepLiveCamera(session: String, chat: String, sending: LiveSending = LiveSending()): LiveCameraAnswer
    fun stopLiveCamera(session: String, chat: String)
}

interface LiveCameraEye {
    interface Watcher {
        fun opened()
        fun saw(frame: CameraFrame)
        fun lost()
    }

    fun sides(): Set<CameraSide>
    fun open(side: CameraSide, watcher: Watcher)
    fun close()
}

interface LivePhone {
    fun isCameraAllowed(): Boolean
    fun isMicAllowed(): Boolean
    fun canListen(): Boolean
    fun isInCall(): Boolean
    fun clockMs(): Long
    fun jpegOf(frame: CameraFrame): ByteArray
}

interface LivePage {
    fun show(state: LiveCameraState)
    fun showPreview(picture: SmallPicture?)
    fun showWords(words: String?)
    fun say(notice: String)
    fun hush()
    fun openChat(): String?
    fun addLine(text: String)
    fun send(heard: String, sending: LiveSending)
}

enum class SignButton { Switch, Stop }

data class LiveCameraSign(val time: String, val canSwitch: Boolean) {
    val buttons: List<SignButton> get() = if (canSwitch) SignButton.entries else listOf(SignButton.Stop)
}

data class LiveCameraState(val question: List<String>? = null, val sign: LiveCameraSign? = null)

object LiveCameraWords {
    const val NAME = "Live camera"
    const val SPOKEN_START = "Arty is watching. Stop is at the top of the screen."
    const val TITLE = "Let Arty watch through this phone's camera?"
    const val NO = "Not now"
    const val YES = "Yes, start watching"
    const val PERMISSION = "Android asks next whether Arty may use the camera."
    const val MIC_PERMISSION = "Android then asks whether Arty may use the microphone, so that you can talk to Arty meanwhile. The camera works without it too."
    const val PHOTO_PERMISSION = "Android asks next whether Arty may use the camera. Arty uses it only when you take a photo or start the live camera."
    const val WATCHING = "Arty is watching"
    const val STARTING = "Starting"
    const val ON_DURING_A_QUESTION = "The camera is on."
    const val OFF = "The live camera is off."
    const val NO_CAMERA = "Arty can't use the camera here. Allow camera access for Arty in Settings."
    const val OVER_BY_ITSELF = "The live camera ended by itself. Press Live to start it again."
    const val LOST = "The live camera ended because Arty couldn't be reached."
    const val TAKEN_AWAY = "The live camera ended because something else took the camera."
    const val CALL = "The live camera ended because of a call."
    const val IN_CALL = "The live camera can't start during a call."
    const val LEFT = "The live camera ended because you left Arty or something covered the red sign."
    const val MODEL_CANT_SEE = "This model can't see, so the live camera doesn't work with it."
    const val CANT_LOOK = "The AI model on Arty's server can't look at pictures, so the live camera can't start."
    private const val MS_PER_SECOND = 1000L
    private const val SECONDS_PER_MINUTE = 60

    fun question(offer: LiveCameraOffer, isAllowed: Boolean, isMicAllowed: Boolean): List<String> = listOfNotNull(
        "Arty gets a small picture every few seconds when something changes, and answers with it in mind. It hears nothing through this.",
        if (offer.goesOnline) "Only the AI model on your own server sees the pictures. An online model you allowed for the camera gets a short description, never a picture."
        else "Only the AI model on your own server sees the pictures.",
        "The pictures are not saved. Arty notes only that you used this, when and for how long.",
        "A red sign with a Stop button stays at the top the whole time. It ends when you press Stop, start a call, leave this chat or leave Arty, and by itself after ${offer.minutes} minutes.",
        "If other people are in view, ask them first.",
        PERMISSION.takeUnless { isAllowed },
        MIC_PERMISSION.takeUnless { isMicAllowed },
    )

    fun inUpdates(title: String): String = "New in Updates: $title"

    fun timeLeft(milliseconds: Long): String {
        val seconds = (maxOf(0L, milliseconds) + MS_PER_SECOND - 1) / MS_PER_SECOND
        return "${seconds / SECONDS_PER_MINUTE}:${(seconds % SECONDS_PER_MINUTE).toString().padStart(2, '0')} left"
    }
}

fun <T> withLiveLine(messages: List<T>, line: T, isLastOpen: Boolean): List<T> =
    if (isLastOpen) messages.dropLast(1) + line + messages.takeLast(1) else messages + line

class LiveCamera(
    private val brain: LiveCameraBrain,
    private val eye: LiveCameraEye,
    ear: LiveEar,
    private val phone: LivePhone,
    private val page: LivePage,
    private val room: SignRoom,
    private val inBackground: (work: () -> Unit) -> Unit,
    private val onMain: (work: () -> Unit) -> Unit,
    private val schedule: (delayMs: Long, work: () -> Unit) -> Cancellable,
) {
    private class Asking(val chat: String) {
        var isAgreed = false
    }

    private class Run(val chat: String, var side: CameraSide, var heardAt: Long) {
        var opening = Any()
        var isOpen = false
        var hasBegun = false
        var session = ""
        var endsAt: Long? = null
        var sentAt: Long? = null
        var isSending = false
        var frame: CameraFrame? = null
        var seen: IntArray? = null
        var timer: Cancellable? = null
        var focusTimer: Cancellable? = null
        val sending = LiveSending()
    }

    private var asking: Asking? = null
    private var question: List<String>? = null
    private var run: Run? = null
    private val talk = LiveTalk(ear, onWords = page::showWords, onSaid = ::sendHeard, onNotice = page::say)

    val isOn: Boolean get() = run != null

    fun sessionFor(chat: String): String? = run?.takeIf { it.chat == chat }?.session?.ifEmpty { null }

    fun ask(chat: String) {
        if (run != null || asking != null) return
        val asked = Asking(chat)
        asking = asked
        fetch({ brain.liveCamera() }, onFailure = { if (asking === asked) giveUp(it.message ?: Problem.GENERIC) }) { offer ->
            when {
                asking !== asked -> Unit
                !offer.canLook -> giveUp(LiveCameraWords.CANT_LOOK)
                else -> {
                    question = LiveCameraWords.question(offer, phone.isCameraAllowed(), phone.isMicAllowed())
                    show()
                }
            }
        }
    }

    fun agree(): Boolean {
        val asked = asking ?: return false
        asked.isAgreed = true
        question = null
        show()
        if (!phone.isCameraAllowed() || !phone.isMicAllowed()) return true
        asking = null
        start(asked.chat)
        return false
    }

    fun permissionAnswered(isGranted: Boolean) {
        val asked = asking?.takeIf { it.isAgreed } ?: return
        if (!isGranted) return giveUp(LiveCameraWords.NO_CAMERA)
        asking = null
        start(asked.chat)
    }

    fun refuse() {
        asking = null
        question = null
        show()
    }

    fun keepTo(chat: String?) {
        if (asking != null && asking?.chat != chat) refuse()
        if (run != null && run?.chat != chat) stop()
    }

    fun keepToModel(canWatch: Boolean) {
        if (canWatch) return
        if (asking != null) refuse()
        end(LiveCameraWords.MODEL_CANT_SEE)
    }

    fun stop() = end(LiveCameraWords.OFF)

    fun leave() = end(LiveCameraWords.LEFT)

    fun networkLost() = end(LiveCameraWords.LOST)

    fun close() {
        stop()
        room.clear()
    }

    fun pageBuilt() {
        val current = run ?: return
        current.focusTimer?.cancel()
        current.focusTimer = schedule(FOCUS_WITHIN_MS) { if (run === current) leave() }
    }

    fun focusChanged(hasFocus: Boolean, isRebuilding: Boolean) {
        if (hasFocus) run?.focusTimer?.cancel() else covered(isRebuilding)
    }

    fun covered(isRebuilding: Boolean) {
        dropWords()
        if (!isRebuilding) leave()
    }

    fun press(button: SignButton) = when (button) {
        SignButton.Switch -> switchSide()
        SignButton.Stop -> stop()
    }

    fun pressMicrophone(): TalkWay {
        val way = LiveTalk.way(isOn, phone.canListen(), phone.isMicAllowed())
        when (way) {
            TalkWay.PhoneWindow -> Unit
            TalkWay.InPage -> {
                page.hush()
                talk.press()
            }
            TalkWay.NoRecogniser -> page.say(LiveTalk.NO_RECOGNISER)
            TalkWay.NoMicrophone -> page.say(LiveTalk.NO_MICROPHONE)
        }
        return way
    }

    fun dropWords() = talk.cancel()

    private fun sendHeard(words: String) {
        run?.let { page.send(words, it.sending) }
    }

    fun switchSide() {
        val current = run ?: return
        if (!current.isOpen || current.side.other !in eye.sides()) return
        if (phone.isInCall()) return end(LiveCameraWords.CALL)
        eye.close()
        current.side = current.side.other
        current.frame = null
        current.seen = null
        open(current)
    }

    private fun giveUp(why: String) {
        refuse()
        page.say(why)
    }

    private fun start(chat: String) {
        if (phone.isInCall()) return page.say(LiveCameraWords.IN_CALL)
        val side = CameraSide.entries.firstOrNull { it in eye.sides() } ?: return page.say(LiveCameraWords.NO_CAMERA)
        val started = Run(chat, side, phone.clockMs())
        run = started
        show()
        keepTicking(started)
        open(started)
    }

    private fun open(current: Run) {
        val opening = Any()
        current.opening = opening
        current.isOpen = false
        val isWanted = { run === current && current.opening === opening }
        eye.open(current.side, object : LiveCameraEye.Watcher {
            override fun opened() {
                if (!isWanted()) return
                current.isOpen = true
                if (!current.hasBegun) begin(current)
            }

            override fun saw(frame: CameraFrame) {
                if (!isWanted()) return
                current.frame = frame
                page.showPreview(LivePicture.preview(frame))
            }

            override fun lost() {
                if (isWanted()) end(if (current.isOpen) LiveCameraWords.TAKEN_AWAY else LiveCameraWords.NO_CAMERA)
            }
        })
    }

    private fun begin(current: Run) {
        current.hasBegun = true
        fetch({ startUnlessOver(current) }, onFailure = { if (run === current) end(it.message ?: Problem.GENERIC) }) { begun ->
            current.session = begun.session
            if (run !== current) return@fetch tellStopped(current)
            current.heardAt = phone.clockMs()
            current.endsAt = phone.clockMs() + begun.secondsLeft * MS_PER_SECOND
            show()
        }
    }

    private fun startUnlessOver(current: Run): LiveCameraStart {
        current.sending.requireOn()
        val begun = brain.startLiveCamera(current.chat, current.sending)
        try {
            current.sending.requireOn()
        } catch (over: ArtyException) {
            brain.stopLiveCamera(begun.session, current.chat)
            throw over
        }
        return begun
    }

    private fun keepTicking(current: Run) {
        current.timer = schedule(TICK_MS) { tick(current) }
    }

    private fun tick(current: Run) {
        if (run !== current) return
        val now = phone.clockMs()
        val endsAt = current.endsAt
        when {
            phone.isInCall() -> return end(LiveCameraWords.CALL)
            endsAt != null && now >= endsAt -> return end(LiveCameraWords.OVER_BY_ITSELF)
            now - current.heardAt >= SILENT_MS -> return end(LiveCameraWords.LOST)
        }
        keepTicking(current)
        show()
        if (current.session.isNotEmpty() && !current.isSending) tell(current, now)
    }

    private fun tell(current: Run, now: Long) {
        val waited = current.sentAt?.let { now - it } ?: Long.MAX_VALUE
        val frame = current.frame.takeIf { waited >= FRAME_EVERY_MS }
        val greys = frame?.let(LivePicture::greys)
        if (greys != null && LivePicture.hasChangedEnough(current.seen, greys)) {
            send(current, { brain.showLiveCamera(current.session, current.chat, phone.jpegOf(frame), current.sending) }) { if (it.isTaken) current.seen = greys }
        } else if (waited >= ALIVE_EVERY_MS) {
            send(current, { brain.keepLiveCamera(current.session, current.chat, current.sending) }) { if (it.isWantedAgain) current.seen = null }
        }
    }

    private fun send(current: Run, request: () -> LiveCameraAnswer, onAnswer: (LiveCameraAnswer) -> Unit = {}) {
        current.isSending = true
        current.sentAt = phone.clockMs()
        val requestUnlessOver = {
            current.sending.begin()
            request()
        }
        fetch(requestUnlessOver, onFailure = {
            current.isSending = false
            if (run === current && it.status != UNREACHABLE) end(it.message ?: Problem.GENERIC)
        }) { answer ->
            current.isSending = false
            if (run !== current) return@fetch
            current.heardAt = phone.clockMs()
            current.endsAt = minOf(current.endsAt ?: Long.MAX_VALUE, phone.clockMs() + answer.secondsLeft * MS_PER_SECOND)
            if (page.openChat() == current.chat) answer.said?.let(page::addLine)
            onAnswer(answer)
        }
    }

    private fun end(why: String) {
        val ended = run ?: return
        run = null
        eye.close()
        talk.cancel()
        ended.sending.end()
        ended.timer?.cancel()
        ended.focusTimer?.cancel()
        ended.frame = null
        page.showPreview(null)
        show()
        tellStopped(ended)
        page.say(why)
    }

    private fun tellStopped(ended: Run) {
        if (ended.session.isNotEmpty()) fetch({ brain.stopLiveCamera(ended.session, ended.chat) }, onFailure = {}) {}
    }

    private fun show() {
        val sign = run?.let { current ->
            LiveCameraSign(current.endsAt?.let { LiveCameraWords.timeLeft(it - phone.clockMs()) } ?: LiveCameraWords.STARTING, eye.sides().size > 1)
        }
        page.show(LiveCameraState(question, sign))
        room.show(sign != null)
    }

    private fun <T> fetch(request: () -> T, onFailure: (ArtyException) -> Unit, onAnswer: (T) -> Unit) = inBackground {
        try {
            val answer = request()
            onMain { onAnswer(answer) }
        } catch (error: ArtyException) {
            onMain { onFailure(error) }
        }
    }

    private companion object {
        const val TICK_MS = 1_000L
        const val ALIVE_EVERY_MS = 5_000L
        const val FRAME_EVERY_MS = 4_500L
        const val SILENT_MS = 15_000L
        const val FOCUS_WITHIN_MS = 1_000L
        const val MS_PER_SECOND = 1_000L
        const val UNREACHABLE = 0
    }
}
