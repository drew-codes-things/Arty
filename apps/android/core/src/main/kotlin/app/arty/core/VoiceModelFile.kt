package app.arty.core

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest

class VoiceModelDownload(part: File, val size: Long, val sha256: String, private val goesOn: () -> Boolean, private val tell: (Long) -> Unit) : OutputStream() {
    private val target = FileOutputStream(part, true)
    var kept = part.length(); private set

    init {
        if (kept > size) startOver()
        tell(kept)
    }

    fun startOver() {
        target.channel.truncate(0)
        kept = 0
        tell(kept)
    }

    override fun write(byte: Int) = write(byteArrayOf(byte.toByte()), 0, 1)

    override fun write(bytes: ByteArray, from: Int, count: Int) {
        if (!goesOn()) throw IOException("the download was stopped")
        if (kept + count > size) throw IOException("the server sent more than the voice model")
        target.write(bytes, from, count)
        kept += count
        tell(kept)
    }

    override fun close() = target.close()
}

class VoiceModelFile(
    private val folder: File,
    private val sha256: String = SpeakerModelCard.SHA256,
    private val size: Long = SpeakerModelCard.BYTES,
    private val freeSpace: (File) -> Long = File::getUsableSpace,
) {
    private val staged = File(folder, "${SpeakerModelCard.FILE}.new")
    private val part = File(folder, "${SpeakerModelCard.FILE}.part")
    val file = File(folder, SpeakerModelCard.FILE)
    val isHere: Boolean get() = file.isFile

    fun take(source: InputStream): Boolean {
        folder.mkdirs()
        try {
            val isTaken = staged.outputStream().use { target -> sumOf(source) { bytes, count -> target.write(bytes, 0, count) } } == sha256 && staged.renameTo(file)
            if (isTaken) part.delete()
            return isTaken
        } finally {
            staged.delete()
        }
    }

    fun fetch(goesOn: () -> Boolean, tell: (Long) -> Unit, ask: (VoiceModelDownload) -> Unit): String? = synchronized(ONE_AT_A_TIME) {
        folder.mkdirs()
        if (freeSpace(folder) < size - part.length()) return OwnVoiceWords.NO_SPACE
        VoiceModelDownload(part, size, sha256, goesOn, tell).use { if (it.kept < size) ask(it) }
        if (part.length() < size) return OwnVoiceWords.BROKE_OFF
        try {
            val isRight = part.inputStream().use { sumOf(it) } == sha256
            if (isRight && part.renameTo(file)) null else OwnVoiceWords.WRONG_FILE
        } finally {
            part.delete()
        }
    }

    fun delete() {
        file.delete()
        part.delete()
    }

    private fun sumOf(source: InputStream, keep: (ByteArray, Int) -> Unit = { _, _ -> }): String {
        val sum = MessageDigest.getInstance("SHA-256")
        val piece = ByteArray(PIECE_BYTES)
        var total = 0L
        while (total <= MOST_BYTES) {
            val read = source.read(piece)
            if (read < 0) break
            sum.update(piece, 0, read)
            keep(piece, read)
            total += read
        }
        return sum.digest().joinToString("") { "%02x".format(it) }
    }

    companion object {
        const val MOST_BYTES = 40_000_000L
        private const val PIECE_BYTES = 65_536
        private val ONE_AT_A_TIME = Any()
    }
}
