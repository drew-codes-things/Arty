package app.arty.core

import java.io.ByteArrayInputStream
import java.security.MessageDigest
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SentenceRecorderTest {
    private class Ear(sound: ShortArray, private val opens: Boolean = true) : WakeEar {
        private val left = ArrayDeque(sound.asList().chunked(NameWatch.READ_SAMPLES).map { it.toShortArray() })
        var isClosed = false
        override fun open() = opens
        override fun read(): ShortArray? = left.removeFirstOrNull()
        override fun close() {
            isClosed = true
        }
    }

    @Test
    fun `a sentence ends by itself soon after the last word`() {
        val ear = Ear(MadeUp.quiet(1.0) + MadeUp.vowel(3.0) + MadeUp.quiet(5.0))
        val sentence = assertNotNull(SentenceRecorder.record(ear) { false })
        assertTrue(sentence.size in 5 * WakeSpotter.SAMPLE_RATE..6 * WakeSpotter.SAMPLE_RATE, "${sentence.size}")
        assertTrue(ear.isClosed)
    }

    @Test
    fun `it never records longer than twelve seconds, also when nobody speaks or nobody stops`() {
        for (sound in listOf(MadeUp.quiet(30.0), MadeUp.vowel(30.0))) assertEquals(SentenceRecorder.MOST_SAMPLES, SentenceRecorder.record(Ear(sound)) { false }?.size)
    }

    @Test
    fun `a stopped lesson, a lost and a busy microphone give no sentence`() {
        val stopped = Ear(MadeUp.quiet(5.0))
        assertNull(SentenceRecorder.record(stopped) { true })
        assertTrue(stopped.isClosed)
        assertNull(SentenceRecorder.record(Ear(MadeUp.quiet(0.9))) { false })
        assertNull(SentenceRecorder.record(Ear(MadeUp.quiet(5.0), opens = false)) { false })
    }

    @Test
    fun `only the measured voice model is kept, and nothing of another file`() {
        val folder = kotlin.io.path.createTempDirectory("model").toFile()
        try {
            val right = ByteArray(200_000) { (it % 251).toByte() }
            val sum = MessageDigest.getInstance("SHA-256").digest(right).joinToString("") { "%02x".format(it) }
            val model = VoiceModelFile(folder.resolve("voice-id"), sum)
            assertFalse(model.take(ByteArrayInputStream(right + 1)))
            assertFalse(model.isHere)
            assertEquals(emptyList(), folder.resolve("voice-id").list()!!.toList())
            assertTrue(model.take(ByteArrayInputStream(right)))
            assertContentEquals(right, model.file.readBytes())
            assertFalse(model.take(ByteArrayInputStream(ByteArray(3))))
            assertContentEquals(right, model.file.readBytes())
        } finally {
            folder.deleteRecursively()
        }
    }

    @Test
    fun `the page says what it does, what leaves the phone, what it costs and when it doesn't listen`() {
        val said = (HeyArtyWords.BEFORE_YOU_SWITCH_IT_ON + HeyArtyWords.WHAT_IT_DOES).joinToString(" ")
        for (part in listOf("Off by default", "Nothing you say leaves the phone", "no sound is stored", "Battery", "After a restart", "Android 14", "notification", "battery saver")) {
            assertTrue(part in said, part)
        }
    }

    @Test
    fun `before the switch it says when it listens, what leaves the phone, how much space it takes and what else can wake it`() {
        val said = HeyArtyWords.BEFORE_YOU_SWITCH_IT_ON
        val parts = listOf("as long as Arty's notice about it is shown", "Nothing you say leaves the phone until the name was heard", " MB of this phone", "\"Hey Archie\"")
        assertEquals(parts.size, said.size)
        parts.zip(said).forEach { (part, line) -> assertTrue(part in line, part) }
        assertTrue(Regex("about [0-9]+ MB").containsMatchIn(said[2]), said[2])
        listOf("only as long as", "comes back at once", "turn it off in Android's settings and the listening stops").forEach { assertTrue(it in said[0], it) }
    }
}
