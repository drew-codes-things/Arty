package app.arty.phone

import android.Manifest
import android.content.ContextWrapper
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.camera2.CameraDevice
import android.media.AudioManager
import android.os.SystemClock
import android.speech.SpeechRecognizer
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import app.arty.core.ArtyBoxVoice
import app.arty.core.CameraFrame
import app.arty.core.CameraHardware
import app.arty.core.CameraSide
import app.arty.core.Cancellable
import app.arty.core.LiveCamera
import app.arty.core.LiveCameraAnswer
import app.arty.core.LiveCameraBrain
import app.arty.core.LiveCameraEye
import app.arty.core.LiveCameraOffer
import app.arty.core.LiveCameraStart
import app.arty.core.LiveCameraState
import app.arty.core.LiveEar
import app.arty.core.LiveLens
import app.arty.core.LivePage
import app.arty.core.LiveSending
import app.arty.core.SignRoom
import app.arty.core.SmallPicture
import app.arty.core.TalkWay
import app.arty.ui.PhoneEar
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

private class FakePhone : ContextWrapper(null) {
    val allowed = mutableSetOf<String>()
    val audio = AudioManager()

    override fun getSystemService(name: String): Any? = audio.takeIf { name == AUDIO_SERVICE }
    override fun checkPermission(permission: String, pid: Int, uid: Int): Int =
        if (permission in allowed) PackageManager.PERMISSION_GRANTED else PackageManager.PERMISSION_DENIED
}

private class FakeCamera : CameraHardware<AutoCloseable, CameraDevice> {
    var device = CameraDevice()
    var callback: CameraDevice.StateCallback? = null

    override fun sides() = setOf(CameraSide.Back)
    override fun reader(side: CameraSide, events: CameraHardware.Events<CameraDevice>) = AutoCloseable {}
    override fun open(side: CameraSide, events: CameraHardware.Events<CameraDevice>) {
        device = CameraDevice()
        callback = LensCallback(events)
    }
    override fun watch(device: CameraDevice, reader: AutoCloseable, events: CameraHardware.Events<CameraDevice>) = events.configured {}
}

private class FakeBrain : LiveCameraBrain {
    override fun liveCamera() = LiveCameraOffer(isEnabled = true, minutes = 10, canLook = true, goesOnline = false)
    override fun startLiveCamera(chat: String, sending: LiveSending) = LiveCameraStart("s1", 600)
    override fun showLiveCamera(session: String, chat: String, jpeg: ByteArray, sending: LiveSending) = LiveCameraAnswer(600, null)
    override fun keepLiveCamera(session: String, chat: String, sending: LiveSending) = LiveCameraAnswer(600, null)
    override fun stopLiveCamera(session: String, chat: String) = Unit
}

private class FakePage : LivePage {
    val heard = mutableListOf<String>()
    override fun show(state: LiveCameraState) = Unit
    override fun showPreview(picture: SmallPicture?) = Unit
    override fun showWords(words: String?) = Unit
    override fun say(notice: String) = Unit
    override fun hush() = Unit
    override fun openChat() = "chat-1"
    override fun addLine(text: String) = Unit
    override fun send(heard: String, sending: LiveSending) {
        this.heard += heard
    }
}

class LivePhoneTest {
    private val phone = FakePhone()
    private val senses = PhoneSenses(phone)
    private val camera = FakeCamera()
    private val page = FakePage()
    private val timers = mutableListOf<() -> Unit>()
    private val schedule = { _: Long, work: () -> Unit -> timers += work; Cancellable { timers -= work } }
    private val live = LiveCamera(
        FakeBrain(), LiveLens(camera, senses::clockMs), PhoneEar(phone) { Intent() }, senses, page, SignRoom(schedule) {},
        inBackground = { it() }, onMain = { it() }, schedule = schedule,
    )
    private var isRebuilding = false

    private fun watch() {
        phone.allowed += listOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)
        live.ask("chat-1")
        live.agree()
        camera.callback!!.onOpened(camera.device)
        assertTrue(live.isOn && camera.device.isOpen)
    }

    private fun pageInFront(): LifecycleRegistry {
        val owner = object : LifecycleOwner {
            override val lifecycle = LifecycleRegistry.createUnsafe(this)
        }
        owner.lifecycle.addObserver(LiveFront(live) { isRebuilding })
        owner.lifecycle.currentState = Lifecycle.State.RESUMED
        return owner.lifecycle
    }

    @AfterTest
    fun forget() {
        SpeechRecognizer.made.clear()
        SpeechRecognizer.isThere = true
        SystemClock.now = 0
    }

    @Test
    fun `each permission is Android's own answer for just that permission`() {
        assertFalse(senses.isCameraAllowed() || senses.isMicAllowed())
        phone.allowed += Manifest.permission.CAMERA
        assertTrue(senses.isCameraAllowed())
        assertFalse(senses.isMicAllowed())
        phone.allowed.clear()
        phone.allowed += Manifest.permission.RECORD_AUDIO
        assertFalse(senses.isCameraAllowed())
        assertTrue(senses.isMicAllowed())
    }

    @Test
    fun `ringing and every kind of call count as a call, a quiet phone does not`() {
        assertFalse(senses.isInCall())
        for (mode in listOf(AudioManager.MODE_RINGTONE, AudioManager.MODE_IN_CALL, AudioManager.MODE_IN_COMMUNICATION)) {
            phone.audio.mode = mode
            assertTrue(senses.isInCall(), "$mode")
        }
    }

    @Test
    fun `the clock runs with the phone's, and the recogniser is looked for`() {
        SystemClock.now = 5_000
        assertEquals(5_000, senses.clockMs())
        assertTrue(senses.canListen())
        SpeechRecognizer.isThere = false
        assertFalse(senses.canListen())
    }

    @Test
    fun `Stop closes Android's camera and ends the recogniser, and words that come later go nowhere`() {
        watch()
        assertEquals(TalkWay.InPage, live.pressMicrophone())
        live.stop()
        assertFalse(camera.device.isOpen)
        val recogniser = SpeechRecognizer.made.single()
        assertEquals(listOf("start", "destroy"), recogniser.calls)
        recogniser.listener!!.onResults(null)
        assertTrue(page.heard.isEmpty())
    }

    @Test
    fun `a second press lets the recogniser finish, its answers reach the page's rules`() {
        val ear = PhoneEar(phone) { Intent() }
        val told = mutableListOf<String>()
        ear.open(object : LiveEar.Listener {
            override fun partly(text: String) { told += "partly" }
            override fun said(text: String) { told += "said" }
            override fun failed(failure: ArtyBoxVoice.Failure) { told += failure.name }
        })
        ear.finish()
        val recogniser = SpeechRecognizer.made.single()
        recogniser.listener!!.onResults(null)
        recogniser.listener!!.onError(SpeechRecognizer.ERROR_NO_MATCH)
        ear.close()
        ear.close()
        assertEquals(listOf("start", "stop", "destroy"), recogniser.calls)
        assertEquals(listOf("said", "NO_SPEECH"), told)
    }

    @Test
    fun `Android's camera that opens after Stop is closed at once`() {
        phone.allowed += listOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)
        live.ask("chat-1")
        live.agree()
        live.stop()
        camera.callback!!.onOpened(camera.device)
        assertFalse(camera.device.isOpen)
    }

    @Test
    fun `a camera that Android takes away or that fails ends it`() {
        val ways = listOf<(CameraDevice.StateCallback) -> Unit>({ it.onDisconnected(camera.device) }, { it.onError(camera.device, 1) })
        for (way in ways) {
            val told = mutableListOf<String>()
            val lens = LiveLens(camera, senses::clockMs)
            lens.open(CameraSide.Back, object : LiveCameraEye.Watcher {
                override fun opened() { told += "opened" }
                override fun saw(frame: CameraFrame) = Unit
                override fun lost() { told += "lost" }
            })
            way(camera.callback!!)
            assertEquals(listOf("lost"), told)
            assertFalse(camera.device.isOpen)
        }
    }

    @Test
    fun `a page that pauses or stops ends it, a page that is rebuilt does not`() {
        for (state in listOf(Lifecycle.State.STARTED, Lifecycle.State.CREATED)) {
            val front = pageInFront()
            watch()
            front.currentState = state
            assertFalse(live.isOn, "$state")
        }
        val front = pageInFront()
        watch()
        isRebuilding = true
        front.currentState = Lifecycle.State.CREATED
        assertTrue(live.isOn)
        isRebuilding = false
        live.stop()
    }

    @Test
    fun `a page that stops without a pause before it ends it too`() {
        val front = LiveFront(live) { false }
        watch()
        front.onStop(object : LifecycleOwner {
            override val lifecycle = LifecycleRegistry.createUnsafe(this)
        })
        assertFalse(live.isOn)
    }

    @Test
    fun `a rebuilt page starts the second in which the focus has to come`() {
        watch()
        val before = timers.size
        pageInFront()
        assertEquals(before + 1, timers.size)
        timers.last()()
        assertFalse(live.isOn)
    }
}
