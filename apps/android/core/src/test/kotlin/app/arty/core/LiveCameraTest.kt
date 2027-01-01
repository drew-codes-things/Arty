package app.arty.core

import java.lang.ref.WeakReference
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

private val OFFER = LiveCameraOffer(isEnabled = true, minutes = 10, canLook = true, goesOnline = false)
private const val CHAT = "chat-1"

private class World(
    var offer: LiveCameraOffer = OFFER,
    var isAllowed: Boolean = true,
    var isMicAllowed: Boolean = true,
    val sides: Set<CameraSide> = setOf(CameraSide.Back, CameraSide.Front),
    val opensByItself: Boolean = true,
    var answer: () -> LiveCameraAnswer = { LiveCameraAnswer(500, null, isTaken = true) },
) : LiveCameraBrain, LiveCameraEye {
    val asked = mutableListOf<String>()
    val wasLitWhenAsked = mutableListOf<Boolean>()
    val opened = mutableListOf<CameraSide>()
    var watcher: LiveCameraEye.Watcher? = null
    var isLit = false
    var now = 1_000_000L
    var isInCall = false
    var shade = 10
    var begin: () -> LiveCameraStart = { LiveCameraStart("s1", 600) }
    val held = mutableListOf<() -> Unit>()
    var isHolding = false
    var isClosed = false
    var viewProblem: ArtyException? = null
    var canListen = true
    var openChat: String? = CHAT
    var whileShrinking: () -> Unit = {}
    var hungUp = 0
    val ear = FakeEar()
    val words = mutableListOf<String?>()
    val heard = mutableListOf<String>()
    val heardIn = mutableListOf<LiveSending>()
    val roomTaken = mutableListOf<Boolean>()
    val soundsWhenHushed = mutableListOf<Boolean>()
    private val roomTimers = mutableListOf<() -> Unit>()
    private val timers = mutableListOf<Pair<Long, () -> Unit>>()
    val states = mutableListOf<LiveCameraState>()
    val previews = mutableListOf<SmallPicture?>()
    val said = mutableListOf<Pair<String, String>>()
    val notices = mutableListOf<String>()

    private val phone = object : LivePhone {
        override fun isCameraAllowed() = isAllowed
        override fun isMicAllowed() = this@World.isMicAllowed
        override fun canListen() = canListen
        override fun isInCall() = this@World.isInCall
        override fun clockMs() = now
        override fun jpegOf(frame: CameraFrame) = byteArrayOf(frame.luma.bytes.first()).also { whileShrinking() }
    }

    private val page = object : LivePage {
        override fun show(state: LiveCameraState) { states += state }
        override fun showPreview(picture: SmallPicture?) { previews += picture }
        override fun showWords(words: String?) { this@World.words += words }
        override fun say(notice: String) { notices += notice }
        override fun hush() { soundsWhenHushed += ear.isOpen }
        override fun openChat() = this@World.openChat
        override fun addLine(text: String) { said += text to openChat!! }
        override fun send(heard: String, sending: LiveSending) {
            this@World.heard += heard
            heardIn += sending
        }
    }

    val room = SignRoom({ _, work -> roomTimers += work; Cancellable { roomTimers -= work } }, { roomTaken += it })

    val live = LiveCamera(
        brain = this, eye = this, ear = ear, phone = phone, page = page, room = room,
        inBackground = { work -> if (isHolding) held += work else work() },
        onMain = { work -> if (!isClosed) work() },
        schedule = { delay, work -> (now + delay to work).let { timer -> timers += timer; Cancellable { timers -= timer } } },
    )

    val state get() = states.lastOrNull() ?: LiveCameraState()
    val timersLeft get() = timers.size

    private fun note(call: String) {
        asked += call
        wasLitWhenAsked += isLit
    }

    override fun liveCamera(): LiveCameraOffer {
        note("view")
        viewProblem?.let { throw it }
        return offer
    }
    override fun startLiveCamera(chat: String, sending: LiveSending): LiveCameraStart {
        note("start $chat")
        return begin()
    }
    override fun showLiveCamera(session: String, chat: String, jpeg: ByteArray, sending: LiveSending): LiveCameraAnswer {
        sending.begin { hungUp++ }
        note("frame $session $chat ${jpeg.single()}")
        return answer()
    }
    override fun keepLiveCamera(session: String, chat: String, sending: LiveSending): LiveCameraAnswer {
        sending.begin { hungUp++ }
        note("alive $session $chat")
        return answer()
    }
    override fun stopLiveCamera(session: String, chat: String) = note("stop $session $chat")

    override fun sides() = sides
    override fun open(side: CameraSide, watcher: LiveCameraEye.Watcher) {
        assertFalse(isLit, "two cameras at once")
        opened += side
        this.watcher = watcher
        isLit = true
        if (opensByItself) watcher.opened()
    }
    override fun close() {
        isLit = false
    }

    fun look() = watcher?.saw(frameOf(64, 48) { _, _ -> shade })

    fun pass(seconds: Int) = repeat(seconds) {
        now += 1000
        if (isLit) look()
        val due = timers.filter { it.first <= now }
        timers -= due.toSet()
        due.forEach { it.second() }
    }

    fun steps(name: String) = asked.filter { it.startsWith("$name ") }

    fun release() {
        isHolding = false
        held.toList().also { held.clear() }.forEach { it() }
    }
}

private fun watching(world: World = World()): World {
    world.live.ask(CHAT)
    world.live.agree()
    return world
}

class LiveCameraTest {
    @Test
    fun `nothing starts before a yes, and the question says exactly what happens`() {
        val world = World()
        world.live.ask(CHAT)
        val question = world.state.question!!.joinToString(" ")
        for (words in listOf("small picture every few seconds", "hears nothing", "Only the AI model on your own server sees the pictures", "not saved",
            "red sign", "Stop button", "after 10 minutes", "If other people are in view")) assertTrue(words in question, words)
        assertFalse("online" in question)
        assertFalse(LiveCameraWords.PERMISSION in question)
        assertFalse(world.isLit)
        world.live.refuse()
        assertNull(world.state.question)
        assertEquals(listOf("view"), world.asked)
        assertTrue(world.opened.isEmpty())
        assertFalse(world.live.isOn)
    }

    @Test
    fun `a model online that was allowed for the camera is named in the question`() {
        assertTrue(LiveCameraWords.question(OFFER.copy(goesOnline = true), isAllowed = true, isMicAllowed = true).any { "short description, never a picture" in it })
    }

    @Test
    fun `Android's own question comes after the yes, with one sentence before it`() {
        val world = World(isAllowed = false)
        world.live.ask(CHAT)
        assertEquals(LiveCameraWords.PERMISSION, world.state.question!!.last())
        assertTrue(world.live.agree())
        assertNull(world.state.question)
        assertTrue(world.opened.isEmpty())
        world.live.permissionAnswered(true)
        assertEquals(listOf("view", "start $CHAT"), world.asked)
        assertTrue(world.live.isOn)
    }

    @Test
    fun `a no to Android's question starts nothing and says what to do`() {
        val world = World(isAllowed = false)
        world.live.ask(CHAT)
        world.live.agree()
        world.live.permissionAnswered(false)
        assertTrue(world.opened.isEmpty())
        assertEquals(listOf(LiveCameraWords.NO_CAMERA), world.notices)
        world.live.permissionAnswered(true)
        assertFalse(world.live.isOn)
    }

    @Test
    fun `the microphone is asked for before the camera is on, and a no to it does not stop the camera`() {
        val world = World(isMicAllowed = false)
        world.live.ask(CHAT)
        assertTrue(LiveCameraWords.MIC_PERMISSION in world.state.question!!)
        assertFalse(LiveCameraWords.PERMISSION in world.state.question!!)
        assertTrue(world.live.agree())
        assertFalse(world.isLit)
        world.live.permissionAnswered(true)
        assertTrue(world.isLit)

        val both = World(isAllowed = false, isMicAllowed = false)
        both.live.ask(CHAT)
        assertEquals(listOf(LiveCameraWords.PERMISSION, LiveCameraWords.MIC_PERMISSION), both.state.question!!.takeLast(2))

        val settled = watching()
        assertTrue(settled.isLit)
    }

    @Test
    fun `a question that comes while it is on says so in one line`() {
        assertEquals("The camera is on.", LiveCameraWords.ON_DURING_A_QUESTION)
        assertEquals("New in Updates: Restart the server?", LiveCameraWords.inUpdates("Restart the server?"))
    }

    @Test
    fun `another chat counts as no, before and after the yes`() {
        val early = World()
        early.live.ask(CHAT)
        early.live.keepTo("chat-2")
        assertNull(early.state.question)
        early.live.agree()
        assertFalse(early.live.isOn)
        val later = World(isAllowed = false)
        later.live.ask(CHAT)
        later.live.agree()
        later.live.keepTo("chat-2")
        later.live.permissionAnswered(true)
        assertFalse(later.live.isOn)
        val calling = watching()
        calling.live.keepTo(null)
        assertFalse(calling.isLit)
        val slow = World().apply { isHolding = true }
        slow.live.ask(CHAT)
        slow.live.keepTo("chat-2")
        slow.release()
        assertNull(slow.state.question)
    }

    @Test
    fun `a second press while asking asks nothing twice`() {
        val world = World()
        world.live.ask(CHAT)
        world.live.ask(CHAT)
        assertEquals(1, world.asked.size)
        world.live.agree()
        world.live.ask(CHAT)
        assertEquals(1, world.asked.count { it == "view" })
        assertNull(world.state.question)
    }

    @Test
    fun `a server whose model can't look or that can't be reached says so before the question`() {
        val blind = World(offer = OFFER.copy(canLook = false))
        blind.live.ask(CHAT)
        assertEquals(listOf(LiveCameraWords.CANT_LOOK), blind.notices)
        assertNull(blind.state.question)
        val away = World().apply { viewProblem = ArtyException(0, "offline") }
        away.live.ask(CHAT)
        assertEquals(listOf("offline"), away.notices)
        blind.offer = OFFER
        blind.live.ask(CHAT)
        assertTrue(blind.state.question != null)
    }

    @Test
    fun `a yes opens the back camera, tells the server and shows the time left`() {
        val world = watching()
        assertEquals(listOf(CameraSide.Back), world.opened)
        assertEquals(listOf("view", "start $CHAT"), world.asked)
        assertEquals(LiveCameraSign("10:00 left", canSwitch = true), world.state.sign)
        world.pass(61)
        assertEquals("7:20 left", world.state.sign!!.time)
    }

    @Test
    fun `the sign is there before the camera and the server have answered`() {
        val world = watching(World(opensByItself = false))
        assertEquals("Starting", world.state.sign!!.time)
        assertEquals(listOf("view"), world.asked)
    }

    @Test
    fun `Stop, leaving, a call and another chat turn the camera off before anything is sent`() {
        val ways = mapOf<String, (World) -> Unit>(
            LiveCameraWords.OFF to { it.live.stop() },
            LiveCameraWords.LEFT to { it.live.leave() },
            LiveCameraWords.LOST to { it.live.networkLost() },
        )
        val all = ways.toList() + (LiveCameraWords.OFF to { world: World -> world.live.keepTo("chat-2") })
        for ((words, end) in all) {
            val world = watching()
            world.look()
            world.wasLitWhenAsked.clear()
            end(world)
            assertFalse(world.isLit)
            assertEquals(listOf(false), world.wasLitWhenAsked)
            assertEquals("stop s1 $CHAT", world.asked.last())
            assertNull(world.state.sign)
            assertNull(world.previews.last())
            assertNull(world.live.sessionFor(CHAT))
            assertEquals(listOf(words), world.notices)
            assertEquals(0, world.timersLeft)
            assertFalse(world.live.isOn)
        }
    }

    @Test
    fun `leaving with nothing on says nothing, and the same chat keeps it on`() {
        val idle = World()
        idle.live.leave()
        idle.live.stop()
        idle.live.networkLost()
        assertTrue(idle.notices.isEmpty() && idle.asked.isEmpty())
        val world = watching()
        world.live.keepTo(CHAT)
        assertTrue(world.live.isOn)
    }

    @Test
    fun `during a call the camera never opens, not even for a moment`() {
        val calling = watching(World().apply { isInCall = true })
        val answeredLate = World(isAllowed = false).apply { isInCall = true }
        answeredLate.live.ask(CHAT)
        answeredLate.live.agree()
        answeredLate.live.permissionAnswered(true)
        for (world in listOf(calling, answeredLate)) {
            assertTrue(world.opened.isEmpty())
            assertEquals(listOf("view"), world.asked)
            assertNull(world.state.sign)
            assertFalse(world.live.isOn)
            assertEquals(listOf(LiveCameraWords.IN_CALL), world.notices)
            assertEquals(0, world.timersLeft)
        }
        val switching = watching()
        switching.isInCall = true
        switching.live.switchSide()
        assertEquals(listOf(CameraSide.Back), switching.opened)
        assertFalse(switching.isLit)
        assertEquals(listOf(LiveCameraWords.CALL), switching.notices)
    }

    @Test
    fun `a phone call ends it within a second`() {
        val world = watching()
        world.isInCall = true
        world.pass(1)
        assertFalse(world.isLit)
        assertEquals(listOf(LiveCameraWords.CALL), world.notices)
    }

    @Test
    fun `another app that takes the camera ends it, a camera that never opens says how to allow it`() {
        val taken = watching()
        taken.watcher!!.lost()
        assertFalse(taken.live.isOn)
        assertFalse(taken.isLit)
        assertEquals(listOf(LiveCameraWords.TAKEN_AWAY), taken.notices)
        val refused = watching(World(opensByItself = false))
        refused.watcher!!.lost()
        assertEquals(listOf(LiveCameraWords.NO_CAMERA), refused.notices)
        assertEquals(listOf("view"), refused.asked)
        val none = watching(World(sides = emptySet()))
        assertEquals(listOf(LiveCameraWords.NO_CAMERA), none.notices)
        assertFalse(none.live.isOn)
    }

    @Test
    fun `a camera that opens after Stop asks for no session`() {
        val world = watching(World(opensByItself = false))
        world.live.stop()
        world.watcher!!.opened()
        world.look()
        assertEquals(listOf("view"), world.asked)
        assertTrue(world.previews.all { it == null })
        assertFalse(world.isLit)
    }

    @Test
    fun `a session that starts after Stop is ended on the server too`() {
        val world = World()
        world.live.ask(CHAT)
        world.begin = {
            world.live.stop()
            LiveCameraStart("s1", 600)
        }
        world.live.agree()
        assertEquals(listOf("view", "start $CHAT", "stop s1 $CHAT"), world.asked)
        assertFalse(world.live.isOn)
    }

    @Test
    fun `a start that waits when Stop is pressed is not sent`() {
        val world = World()
        world.live.ask(CHAT)
        world.isHolding = true
        world.live.agree()
        world.live.stop()
        world.release()
        assertEquals(listOf("view"), world.asked)
        assertEquals(listOf(LiveCameraWords.OFF), world.notices)
    }

    @Test
    fun `a session that starts after the app was closed is ended on the server too`() {
        val world = World()
        world.live.ask(CHAT)
        world.begin = {
            world.live.close()
            world.isClosed = true
            LiveCameraStart("s1", 600)
        }
        world.live.agree()
        assertEquals(listOf("view", "start $CHAT", "stop s1 $CHAT"), world.asked)
    }

    @Test
    fun `a refused start turns the camera off and says why`() {
        val world = watching(World().apply { begin = { throw ArtyException(403, "switched off") } })
        assertFalse(world.isLit)
        assertEquals(listOf("switched off"), world.notices)
    }

    @Test
    fun `a start that is never answered ends after 15 seconds`() {
        val world = World()
        world.live.ask(CHAT)
        world.isHolding = true
        world.live.agree()
        world.pass(14)
        assertTrue(world.isLit)
        world.pass(1)
        assertFalse(world.isLit)
        assertEquals(listOf(LiveCameraWords.LOST), world.notices)
    }

    @Test
    fun `a small picture goes only when it changed enough, else a sign of life`() {
        val world = watching()
        world.pass(5)
        assertEquals(listOf("frame s1 $CHAT 10"), world.steps("frame"))
        world.pass(15)
        assertEquals(1, world.steps("frame").size)
        assertEquals(3, world.steps("alive").size)
        world.shade = 100
        world.pass(5)
        assertEquals(2, world.steps("frame").size)
    }

    @Test
    fun `a picture the server was too busy for is offered again, never sooner than the server takes one`() {
        val world = World(answer = { LiveCameraAnswer(500, null, isTaken = false) })
        watching(world)
        world.pass(10)
        assertEquals(2, world.steps("frame").size)
    }

    @Test
    fun `a picture the server asks for again is sent although the view stayed the same`() {
        val world = watching()
        world.pass(12)
        assertEquals(1, world.steps("frame").size)
        world.answer = { LiveCameraAnswer(500, null, isTaken = true, isWantedAgain = true) }
        world.pass(12)
        assertTrue(world.steps("frame").size >= 2)
    }

    @Test
    fun `a model that can't see ends it with one sentence, and takes an open question away`() {
        val world = watching()
        world.live.keepToModel(canWatch = true)
        assertTrue(world.isLit)
        world.live.keepToModel(canWatch = false)
        assertFalse(world.isLit)
        assertEquals(listOf(LiveCameraWords.MODEL_CANT_SEE), world.notices)
        assertEquals(1, world.steps("stop").size)
        val asking = World()
        asking.live.ask(CHAT)
        asking.live.keepToModel(canWatch = false)
        assertNull(asking.state.question)
        assertTrue(asking.notices.isEmpty())
    }

    @Test
    fun `one request at a time`() {
        val world = watching()
        world.pass(1)
        world.isHolding = true
        world.shade = 100
        world.pass(12)
        assertEquals(1, world.held.size)
    }

    @Test
    fun `it ends at its time, without an answer for 15 seconds and when the server says it is over`() {
        val timed = watching(World().apply { begin = { LiveCameraStart("s1", 3) } })
        timed.pass(3)
        assertFalse(timed.isLit)
        assertEquals(listOf(LiveCameraWords.OVER_BY_ITSELF), timed.notices)
        val lost = watching(World(answer = { throw ArtyException(0, "offline") }))
        lost.pass(14)
        assertTrue(lost.isLit)
        lost.pass(1)
        assertFalse(lost.isLit)
        assertEquals(listOf(LiveCameraWords.LOST), lost.notices)
        for (status in listOf(410, 502, ArtyClient.IDENTITY_NOT_PROVEN)) {
            val over = watching(World(answer = { throw ArtyException(status, "has ended") }))
            over.pass(1)
            assertFalse(over.isLit)
            assertEquals(listOf("has ended"), over.notices)
        }
    }

    @Test
    fun `the server's time can shorten what is left, never lengthen it`() {
        val longer = watching(World(answer = { LiveCameraAnswer(99_999, null) }))
        longer.pass(6)
        assertEquals("9:54 left", longer.state.sign!!.time)
        val shorter = watching(World(answer = { LiveCameraAnswer(60, null) }))
        shorter.pass(2)
        assertEquals("0:59 left", shorter.state.sign!!.time)
    }

    @Test
    fun `the other camera replaces the first and the session goes on`() {
        val world = watching()
        world.pass(1)
        val first = world.watcher!!
        world.live.switchSide()
        assertEquals(listOf(CameraSide.Back, CameraSide.Front), world.opened)
        first.lost()
        assertTrue(world.live.isOn)
        world.pass(5)
        assertEquals(2, world.steps("frame").size)
        assertEquals(1, world.steps("start").size)
        world.live.switchSide()
        assertEquals(CameraSide.Back, world.opened.last())
    }

    @Test
    fun `a phone with one camera uses it and offers no change`() {
        val world = watching(World(sides = setOf(CameraSide.Front)))
        assertEquals(listOf(CameraSide.Front), world.opened)
        assertFalse(world.state.sign!!.canSwitch)
        world.live.switchSide()
        assertEquals(1, world.opened.size)
    }

    @Test
    fun `what was asked to be told arrives as one line in its chat`() {
        val lines = ArrayDeque(listOf<String?>("The kettle.", null, null))
        val world = watching(World(answer = { LiveCameraAnswer(500, lines.removeFirstOrNull(), isTaken = true) }))
        world.pass(12)
        assertEquals(listOf("The kettle." to CHAT), world.said)
    }

    @Test
    fun `a message carries the session only in its own chat and only while it is on`() {
        val world = World()
        assertNull(world.live.sessionFor(CHAT))
        watching(world)
        assertEquals("s1", world.live.sessionFor(CHAT))
        assertNull(world.live.sessionFor("chat-2"))
        world.live.stop()
        assertNull(world.live.sessionFor(CHAT))
    }

    @Test
    fun `the time left is counted in minutes and seconds`() {
        assertEquals("10:00 left", LiveCameraWords.timeLeft(599_200))
        assertEquals("0:00 left", LiveCameraWords.timeLeft(-3_000))
    }

    @Test
    fun `a line lands above a message that is still open, so its delivery stays its own`() {
        assertEquals(listOf("hi", "told"), withLiveLine(listOf("hi"), "told", isLastOpen = false))
        assertEquals(listOf("told", "hi"), withLiveLine(listOf("hi"), "told", isLastOpen = true))
        assertEquals(listOf("told"), withLiveLine(emptyList(), "told", isLastOpen = true))
    }

    private val endings = mapOf<String, (World) -> Unit>(
        "Stop" to { it.live.press(SignButton.Stop) },
        "leaving" to { it.live.leave() },
        "the network" to { it.live.networkLost() },
        "another chat" to { it.live.keepTo("chat-2") },
        "the shade" to { it.live.focusChanged(hasFocus = false, isRebuilding = false) },
        "a pause" to { it.live.covered(isRebuilding = false) },
        "the app closing" to { it.live.close() },
        "a lost camera" to { it.watcher!!.lost() },
        "a phone call" to { it.isInCall = true; it.pass(1) },
        "the time limit" to { it.pass(600) },
        "a page without focus" to { it.live.pageBuilt(); it.pass(1) },
        "the server" to { it.answer = { throw ArtyException(410, "has ended") }; it.pass(10) },
    )

    @Test
    fun `whatever ends it, camera, microphone and sending are off in the same step and what was heard is thrown away`() {
        for ((why, end) in endings) {
            val world = watching()
            assertEquals(TalkWay.InPage, world.live.pressMicrophone())
            world.ear.heard.single().partly("what do I")
            assertTrue(world.isLit && world.ear.isOpen, why)
            end(world)
            assertFalse(world.live.isOn, why)
            assertFalse(world.isLit, why)
            assertFalse(world.ear.isOpen, why)
            assertNull(world.words.last(), why)
            val sent = world.asked.size
            world.ear.heard.single().said("what do I do next")
            world.pass(20)
            assertTrue(world.heard.isEmpty(), why)
            assertEquals(sent, world.asked.size, why)
        }
    }

    @Test
    fun `what is heard while it is on is sent, and Arty is quiet before the microphone opens`() {
        val world = watching()
        world.live.pressMicrophone()
        assertEquals(listOf(false), world.soundsWhenHushed)
        world.ear.heard.single().said("what next?")
        assertEquals(listOf("what next?"), world.heard)
    }

    @Test
    fun `what was heard may be sent until the camera ends, and asking so leaves the picture on its way to be hung up`() {
        val world = watching()
        world.live.pressMicrophone()
        world.ear.heard.single().said("what next?")
        val sending = world.heardIn.single()
        world.answer = {
            sending.requireOn()
            world.live.stop()
            assertEquals(1, world.hungUp)
            LiveCameraAnswer(500, null)
        }
        world.pass(1)
        assertEquals(1, world.steps("frame").size)
        assertFailsWith<ArtyException> { sending.requireOn() }
        assertFailsWith<ArtyException> { sending.begin() }
    }

    @Test
    fun `the microphone button opens the phone's window only while no sign is up, and says why it can't listen`() {
        val world = World()
        assertEquals(TalkWay.PhoneWindow, world.live.pressMicrophone())
        assertTrue(world.ear.heard.isEmpty() && world.notices.isEmpty())
        watching(world)
        world.canListen = false
        world.live.pressMicrophone()
        world.canListen = true
        world.isMicAllowed = false
        world.live.pressMicrophone()
        assertEquals(listOf(LiveTalk.NO_RECOGNISER, LiveTalk.NO_MICROPHONE), world.notices)
        assertTrue(world.ear.heard.isEmpty())
    }

    @Test
    fun `a picture that waits when Stop is pressed is not sent`() {
        val world = watching()
        world.isHolding = true
        world.pass(1)
        world.live.stop()
        world.release()
        assertTrue(world.steps("frame").isEmpty(), world.asked.toString())
    }

    @Test
    fun `Stop while the picture is made smaller sends nothing`() {
        val world = watching()
        world.whileShrinking = { world.live.stop() }
        world.pass(1)
        assertTrue(world.steps("frame").isEmpty(), world.asked.toString())
        assertFalse(world.isLit)
    }

    @Test
    fun `Stop cancels the request that runs, and its answer changes nothing`() {
        val world = watching()
        world.answer = {
            world.live.stop()
            assertEquals(1, world.hungUp)
            LiveCameraAnswer(500, "It boils.", isTaken = true)
        }
        world.pass(1)
        assertTrue(world.said.isEmpty())
        assertNull(world.state.sign)
    }

    @Test
    fun `losing the focus or the front ends it, a page that is rebuilt keeps the camera but not the microphone`() {
        val steps = listOf<(World, Boolean) -> Unit>(
            { world, isRebuilding -> world.live.focusChanged(hasFocus = false, isRebuilding) },
            { world, isRebuilding -> world.live.covered(isRebuilding) },
        )
        for (step in steps) {
            val left = watching()
            step(left, false)
            assertFalse(left.live.isOn)
            assertEquals(listOf(LiveCameraWords.LEFT), left.notices)
            val turned = watching()
            turned.live.pressMicrophone()
            step(turned, true)
            assertTrue(turned.live.isOn)
            assertFalse(turned.ear.isOpen)
        }
        val seen = watching()
        seen.live.focusChanged(hasFocus = true, isRebuilding = false)
        assertTrue(seen.live.isOn)
    }

    @Test
    fun `a rebuilt page ends it unless the focus comes within a second`() {
        val covered = watching()
        covered.live.pageBuilt()
        assertTrue(covered.live.isOn)
        covered.pass(1)
        assertFalse(covered.isLit)
        assertEquals(listOf(LiveCameraWords.LEFT), covered.notices)
        val seen = watching()
        seen.live.pageBuilt()
        seen.live.focusChanged(hasFocus = true, isRebuilding = false)
        seen.pass(5)
        assertTrue(seen.live.isOn)
        val idle = World()
        idle.live.pageBuilt()
        assertEquals(0, idle.timersLeft)
    }

    @Test
    fun `an old page's second does not end the next live camera`() {
        val world = watching()
        world.live.pageBuilt()
        world.live.pageBuilt()
        world.live.stop()
        assertEquals(0, world.timersLeft)
        watching(world)
        world.pass(2)
        assertTrue(world.live.isOn)
    }

    @Test
    fun `every button on the sign does what it says`() {
        val world = watching()
        assertEquals(listOf(SignButton.Switch, SignButton.Stop), world.state.sign!!.buttons)
        world.live.press(SignButton.Switch)
        assertEquals(CameraSide.Front, world.opened.last())
        world.live.press(SignButton.Stop)
        assertFalse(world.live.isOn)
        assertEquals(listOf(SignButton.Stop), LiveCameraSign("", canSwitch = false).buttons)
    }

    @Test
    fun `the room of the sign follows the sign, and closing the app gives it back at once`() {
        val world = watching()
        assertEquals(listOf(true), world.roomTaken)
        world.live.stop()
        assertEquals(listOf(true), world.roomTaken)
        world.live.close()
        assertEquals(listOf(true, false), world.roomTaken)
    }

    @Test
    fun `a failure lets the next picture go`() {
        val world = watching(World(answer = { throw ArtyException(0, "offline") }))
        world.pass(1)
        world.answer = { LiveCameraAnswer(500, null, isTaken = true) }
        world.pass(5)
        assertEquals(2, world.steps("frame").size)
    }

    @Test
    fun `a failure that arrives late does not end the next live camera`() {
        val slowPicture = watching()
        slowPicture.answer = {
            slowPicture.live.stop()
            slowPicture.answer = { LiveCameraAnswer(500, null, isTaken = true) }
            watching(slowPicture)
            throw ArtyException(502, "too late")
        }
        slowPicture.pass(1)
        assertTrue(slowPicture.live.isOn)
        assertEquals(listOf(LiveCameraWords.OFF), slowPicture.notices)

        val slowStart = World()
        slowStart.begin = {
            slowStart.live.stop()
            slowStart.begin = { LiveCameraStart("s2", 600) }
            watching(slowStart)
            throw ArtyException(502, "too late")
        }
        watching(slowStart)
        assertTrue(slowStart.live.isOn)
        assertEquals("s2", slowStart.live.sessionFor(CHAT))
    }

    @Test
    fun `the 15 seconds count from the answer to the start`() {
        val world = World(answer = { throw ArtyException(0, "offline") })
        world.live.ask(CHAT)
        world.isHolding = true
        world.live.agree()
        world.pass(10)
        world.release()
        world.pass(14)
        assertTrue(world.live.isOn)
        world.pass(1)
        assertFalse(world.live.isOn)
    }

    @Test
    fun `one answer about the permission starts one live camera, and never one without a yes`() {
        val world = World(isAllowed = false)
        world.live.ask(CHAT)
        world.live.permissionAnswered(true)
        assertFalse(world.live.isOn)
        assertTrue(world.state.question != null)
        world.live.agree()
        world.live.permissionAnswered(true)
        world.live.permissionAnswered(true)
        assertEquals(1, world.opened.size)
        world.live.stop()
        world.live.permissionAnswered(true)
        assertFalse(world.live.isOn)
    }

    @Test
    fun `the other camera sends its own first picture and nothing of the side before`() {
        val world = watching()
        world.pass(1)
        world.look()
        world.live.switchSide()
        world.watcher = null
        world.pass(5)
        assertEquals(1, world.steps("frame").size)
        world.live.switchSide()
        world.pass(5)
        assertEquals(2, world.steps("frame").size)
    }

    @Test
    fun `a second press before the other camera is open opens no third one, and losing it says so`() {
        val world = watching(World(opensByItself = false))
        world.watcher!!.opened()
        world.live.switchSide()
        world.live.switchSide()
        assertEquals(listOf(CameraSide.Back, CameraSide.Front), world.opened)
        world.watcher!!.lost()
        assertEquals(listOf(LiveCameraWords.NO_CAMERA), world.notices)
    }

    @Test
    fun `no picture is kept after the end`() {
        val world = watching()
        val seen = { frameOf(64, 48) { _, _ -> 1 }.let { frame -> world.watcher!!.saw(frame); WeakReference(frame) } }()
        world.live.stop()
        repeat(50) { if (seen.get() != null) { System.gc(); Thread.sleep(10) } }
        assertNull(seen.get())
        assertTrue(world.watcher != null)
    }

    @Test
    fun `a line arrives only in the chat it was asked in`() {
        val world = World(answer = { LiveCameraAnswer(500, "The kettle.", isTaken = true) })
        world.openChat = "chat-2"
        watching(world)
        world.pass(1)
        assertTrue(world.said.isEmpty())
    }
}
