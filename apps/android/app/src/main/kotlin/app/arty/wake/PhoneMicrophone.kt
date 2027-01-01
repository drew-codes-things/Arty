package app.arty.wake

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.MediaRecorder
import android.util.Log
import app.arty.core.NameWatch
import app.arty.core.WakeEar
import app.arty.core.WakeSpotter

class PhoneMicrophone : WakeEar {
    private var recorder: AudioRecord? = null
    private val samples = ShortArray(NameWatch.READ_SAMPLES)
    val session: Int get() = recorder?.audioSessionId ?: AudioManager.AUDIO_SESSION_ID_GENERATE

    override fun open(): Boolean {
        val opened = try {
            newRecorder()
        } catch (error: SecurityException) {
            Log.w("Arty", "no microphone access", error)
            return false
        }
        recorder = opened
        if (isRecording(opened)) return true
        close()
        return false
    }

    private fun isRecording(opened: AudioRecord): Boolean {
        if (opened.state != AudioRecord.STATE_INITIALIZED) return false
        opened.startRecording()
        return opened.recordingState == AudioRecord.RECORDSTATE_RECORDING
    }

    @SuppressLint("MissingPermission")
    private fun newRecorder(): AudioRecord {
        val least = AudioRecord.getMinBufferSize(WakeSpotter.SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        return AudioRecord(
            MediaRecorder.AudioSource.VOICE_RECOGNITION, WakeSpotter.SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
            maxOf(least, BUFFERED_READS * samples.size * Short.SIZE_BYTES),
        )
    }

    override fun read(): ShortArray? = samples.takeIf { recorder?.read(it, 0, it.size) == it.size }

    override fun close() {
        recorder?.release()
        recorder = null
        samples.fill(0)
    }

    private companion object {
        const val BUFFERED_READS = 4
    }
}
