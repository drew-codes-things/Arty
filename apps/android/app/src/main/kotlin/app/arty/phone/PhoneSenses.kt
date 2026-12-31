package app.arty.phone

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.SystemClock
import android.speech.SpeechRecognizer
import androidx.core.content.ContextCompat
import app.arty.core.CameraFrame
import app.arty.core.LivePhone

fun isCameraAllowed(context: Context): Boolean = isAllowed(context, Manifest.permission.CAMERA)

private fun isAllowed(context: Context, permission: String): Boolean =
    ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

class PhoneSenses(private val context: Context) : LivePhone {
    override fun isCameraAllowed(): Boolean = isCameraAllowed(context)
    override fun isMicAllowed(): Boolean = isAllowed(context, Manifest.permission.RECORD_AUDIO)
    override fun canListen(): Boolean = SpeechRecognizer.isRecognitionAvailable(context)
    override fun isInCall(): Boolean = (context.getSystemService(Context.AUDIO_SERVICE) as AudioManager).mode > AudioManager.MODE_NORMAL
    override fun clockMs(): Long = SystemClock.elapsedRealtime()
    override fun jpegOf(frame: CameraFrame): ByteArray = app.arty.phone.jpegOf(frame)
}
