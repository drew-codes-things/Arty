package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class NameWatchTest {
    private val free = WakeConditions(isInCall = false, isAnotherRecording = false, isArtyBusy = false, isSavingBattery = false)
    private val log = mutableListOf<String>()

    private inner class Ear(private val sounds: ArrayDeque<ShortArray?> = ArrayDeque(), private val opens: Boolean = true) : WakeEar {
        override fun open() = opens.also { log += if (it) "open" else "busy" }
        override fun read(): ShortArray? = if (sounds.isEmpty()) ShortArray(NameWatch.READ_SAMPLES) else sounds.removeFirst()
        override fun close() {
            log += "close"
        }
    }

    private fun run(ear: WakeEar, looks: List<WakeConditions>, embedding: WakeEmbedding = CountingEmbedding()) {
        val left = ArrayDeque(looks)
        NameWatch(ear, NameListener(WakeSpotter(embedding, MadeUp.lastFrameDecides)) { false }, { left.removeFirst() }, { log += it }, { log += "name" }, { log += "sleep $it" })
            .runUntil { left.isEmpty() }
    }

    @Test
    fun `a call, another recorder, Arty itself and battery saver each close the microphone, and it opens again after`() {
        for ((pause, conditions) in mapOf(
            WakePause.Call to free.copy(isInCall = true), WakePause.OtherApp to free.copy(isAnotherRecording = true),
            WakePause.ArtySpeaks to free.copy(isArtyBusy = true), WakePause.BatterySaver to free.copy(isSavingBattery = true),
        )) {
            log.clear()
            run(Ear(), listOf(free, conditions, free))
            assertEquals(listOf("open", HeyArtyWords.LISTENING, "close", pause.words, "sleep 2000", "open", HeyArtyWords.LISTENING, "close"), log, pause.name)
        }
    }

    @Test
    fun `a busy microphone is told and tried again`() {
        run(Ear(opens = false), listOf(free, free))
        assertEquals(listOf("busy", HeyArtyWords.MICROPHONE_BUSY, "sleep 2000", "busy", HeyArtyWords.MICROPHONE_BUSY, "sleep 2000"), log)
        log.clear()
        run(Ear(ArrayDeque(listOf(null))), listOf(free))
        assertEquals(listOf("open", HeyArtyWords.LISTENING, "close", HeyArtyWords.MICROPHONE_BUSY, "sleep 2000"), log)
    }

    @Test
    fun `the microphone is closed before the voice request starts, and stays closed for a while`() {
        val talk = MadeUp.quiet(1.0) + MadeUp.vowel(3.0)
        val sounds = talk.asList().chunked(NameWatch.READ_SAMPLES).map { it.toShortArray() }
        run(Ear(ArrayDeque(sounds)), List(20) { free }, CountingEmbedding { it in 20..21 })
        assertEquals(listOf("open", HeyArtyWords.LISTENING, "close", "name", "sleep 6000", "open"), log.take(6))
    }

    @Test
    fun `whatever breaks, the microphone is closed`() {
        var looks = 0
        val watch = NameWatch(Ear(), NameListener(WakeSpotter(CountingEmbedding(), MadeUp.lastFrameDecides)) { false }, { if (looks++ > 0) error("broken") else free }, {}, {}, {})
        assertTrue(runCatching { watch.runUntil { false } }.isFailure)
        assertEquals(listOf("open", "close"), log)
    }
}
