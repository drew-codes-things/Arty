package app.arty.core

import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder

object WakeSamples {
    const val WAV_HEADER_BYTES = 44
    val modelFolder = File("../../../voice/models/hey-arty")
    val facts = JSONObject(bytesOf("facts.json").decodeToString())
    val names: List<String> = facts.keys().asSequence().sorted().toList()
    val classifier = WakeClassifier(NumpyFile.readAll(File(modelFolder, "hey_arty.npz").inputStream()))

    private fun bytesOf(name: String) = checkNotNull(javaClass.getResourceAsStream("/wake/$name")) { name }.readBytes()

    private fun numbers(bytes: ByteArray) = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)

    fun clip(name: String): ShortArray {
        val sound = numbers(bytesOf("$name.wav")).position(WAV_HEADER_BYTES).slice().order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
        return ShortArray(sound.remaining()).also { sound.get(it) }
    }

    fun framesOf(name: String): Array<FloatArray> {
        val all = numbers(bytesOf("$name.frames")).asFloatBuffer()
        return Array(all.remaining() / WakeSpotter.EMBEDDING_SIZE) { FloatArray(WakeSpotter.EMBEDDING_SIZE).also { row -> all.get(row) } }
    }

    fun withQuiet(samples: ShortArray, before: Int = 32_000, after: Int = 32_000): ShortArray =
        ShortArray(before + samples.size + after) { samples.getOrElse(it - before) { 0 } }
}

class RecordedEmbedding(name: String) : WakeEmbedding {
    private val frames = WakeSamples.framesOf(name)
    private val whole = WakeSamples.clip(name).let { clip ->
        val lead = WakeSpotter.LEAD_SAMPLES + maxOf(0, WakeSpotter.FIRST_FRAME_SAMPLES - clip.size)
        FloatArray(lead + clip.size) { if (it < lead) 0f else WakeSpotter.loudness(clip[it - lead]) }
    }
    val asked = mutableListOf<Int>()

    override fun framesOf(samples: FloatArray): Array<FloatArray> {
        asked += samples.size
        val hop = WakeSpotter.FRAME_HOP_SAMPLES
        val first = (0..(whole.size - samples.size) / hop).first { at -> samples.indices.all { whole[at * hop + it] == samples[it] } }
        val count = (samples.size - WakeSpotter.FIRST_FRAME_SAMPLES) / hop + 1
        return frames.copyOfRange(first, first + count)
    }
}
