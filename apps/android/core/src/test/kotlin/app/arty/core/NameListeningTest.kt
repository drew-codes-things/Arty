package app.arty.core

import java.io.File
import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.locks.LockSupport
import kotlin.io.path.createTempDirectory
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class NameListeningTest {
    private val folder = createTempDirectory("sessions").toFile()
    private val opened = AtomicInteger()
    private val closed = AtomicInteger()
    private val reasons = Collections.synchronizedList(mutableListOf<String>())
    private var over = CountDownLatch(1)
    private var microphoneOpened = CountDownLatch(1)
    @Volatile private var canShowNotice = true
    @Volatile private var opensMicrophone = 0
    private val voice = KeptVoiceModel {
        opened.incrementAndGet()
        SpeakerModel(object : VoiceEmbedding {
            override fun vectorOf(features: Array<FloatArray>) = floatArrayOf(1f)

            override fun close() {
                closed.incrementAndGet()
            }
        })
    }
    private val voiceFile = VoiceModelFile(folder).also { File(folder, SpeakerModelCard.FILE).writeText("made up") }

    private val ear = object : WakeEar {
        override fun open() = true.also {
            opensMicrophone++
            microphoneOpened.countDown()
        }
        override fun read() = ShortArray(NameWatch.READ_SAMPLES).also { LockSupport.parkNanos(1_000_000) }
        override fun close() = Unit
    }

    @AfterTest
    fun clear() {
        folder.deleteRecursively()
    }

    private fun spotter(): WakeSpotter {
        opened.incrementAndGet()
        return WakeSpotter(object : WakeEmbedding {
            override fun framesOf(samples: FloatArray) = emptyArray<FloatArray>()

            override fun close() {
                closed.incrementAndGet()
            }
        }, MadeUp.lastFrameDecides)
    }

    private fun watch(spotter: WakeSpotter): NameWatch {
        voice.of(voiceFile)
        val free = WakeConditions(isInCall = false, isAnotherRecording = false, isArtyBusy = false, isSavingBattery = false)
        return NameWatch(ear, NameListener(spotter) { true }, { free }, {}, {}, Thread::sleep)
    }

    private fun listening(open: () -> WakeSpotter? = ::spotter, watchWith: (WakeSpotter) -> NameWatch = ::watch): NameListening {
        over = CountDownLatch(1)
        microphoneOpened = CountDownLatch(1)
        return NameListening(open, watchWith, { canShowNotice }, { reasons += it }, {
            voice.forget()
            over.countDown()
        })
    }

    private fun comes(sign: CountDownLatch) = assertTrue(sign.await(WAIT_SECONDS, TimeUnit.SECONDS))

    @Test
    fun `fifty starts and stops close every session they opened`() {
        repeat(50) {
            val listening = listening()
            listening.start()
            listening.start()
            comes(microphoneOpened)
            listening.stop()
            comes(over)
        }
        assertEquals(100 to 100, opened.get() to closed.get())
        assertEquals(emptyList(), reasons.toList())
    }

    @Test
    fun `a start that breaks off after the session was opened closes it`() {
        val listening = listening(watchWith = {
            voice.of(voiceFile)
            throw InterruptedException()
        })
        listening.start()
        comes(over)
        assertEquals(2 to 2, opened.get() to closed.get())
    }

    @Test
    fun `without a model it says so and opens no microphone`() {
        listening(open = { null }).start()
        waitForReason()
        assertEquals(listOf(HeyArtyWords.NO_MODEL), reasons.toList())
        assertEquals(0, opensMicrophone)
    }

    @Test
    fun `once its notice can't be shown it stops, closes and says why`() {
        val listening = listening()
        listening.start()
        comes(microphoneOpened)
        canShowNotice = false
        comes(over)
        waitForReason()
        assertEquals(listOf(HeyArtyWords.NEEDS_NOTICE), reasons.toList())
        assertEquals(opened.get(), closed.get())
    }

    @Test
    fun `without a notice from the start the microphone stays closed`() {
        canShowNotice = false
        listening().start()
        comes(over)
        assertEquals(0, opensMicrophone)
    }

    @Test
    fun `after a stop it doesn't start again`() {
        val listening = listening()
        listening.stop()
        listening.start()
        assertFalse(listening.isRunning)
        assertEquals(0, opened.get())
    }

    @Test
    fun `forgetting the voice model closes it, and a check that comes too late hears nothing`() {
        val model = assertNotNull(voice.of(voiceFile))
        voice.of(voiceFile)
        assertEquals(1, opened.get())
        voice.forget()
        voice.forget()
        assertEquals(1, closed.get())
        assertEquals(emptyList(), model.listen(MadeUp.vowel(3.0)).pieces)
        voiceFile.delete()
        assertEquals(null, voice.of(voiceFile))
    }

    @Test
    fun `a session whose first question fails is closed, one that answers stays open`() {
        val session = AutoCloseable { closed.incrementAndGet() }
        assertEquals("input", session.closedUnless { "input" })
        assertEquals(0, closed.get())
        assertFailsWith<IllegalStateException> { session.closedUnless { error("no input") } }
        assertEquals(1, closed.get())
    }

    private fun waitForReason() {
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(WAIT_SECONDS)
        while (reasons.isEmpty() && System.nanoTime() < until) Thread.sleep(1)
    }

    private companion object {
        const val WAIT_SECONDS = 10L
    }
}
