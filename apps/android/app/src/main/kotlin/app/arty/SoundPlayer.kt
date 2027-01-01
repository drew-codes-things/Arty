package app.arty

import android.media.AudioAttributes
import android.media.MediaDataSource
import android.media.MediaPlayer
import android.util.Log
import kotlinx.coroutines.suspendCancellableCoroutine
import java.io.IOException
import kotlin.coroutines.resume

object SoundPlayer {
    private const val TAG = "SoundPlayer"
    private const val END_OF_SOUND = -1

    private class InMemory(private val sound: ByteArray) : MediaDataSource() {
        override fun getSize(): Long = sound.size.toLong()

        override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
            if (position >= sound.size) return END_OF_SOUND
            val count = minOf(size, sound.size - position.toInt())
            sound.copyInto(buffer, offset, position.toInt(), position.toInt() + count)
            return count
        }

        override fun close() = Unit
    }

    suspend fun play(wav: ByteArray): Boolean = suspendCancellableCoroutine { waiting ->
        val player = MediaPlayer()
        var hasBegun = false
        val end = { isPlayed: Boolean ->
            player.release()
            if (waiting.isActive) waiting.resume(isPlayed)
        }
        waiting.invokeOnCancellation { player.release() }
        try {
            player.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            player.setDataSource(InMemory(wav))
            player.setOnCompletionListener { end(true) }
            player.setOnErrorListener { _, _, _ -> end(hasBegun); true }
            player.prepare()
            player.start()
            hasBegun = true
        } catch (error: IOException) {
            Log.w(TAG, "a sentence from the server could not be played", error)
            end(false)
        }
    }
}
