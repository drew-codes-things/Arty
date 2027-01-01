package app.arty.wake

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import app.arty.core.HeyArtyWords
import app.arty.core.OwnVoice
import app.arty.core.VoiceFile
import app.arty.core.VoiceModelFile
import java.io.File
import java.util.concurrent.ConcurrentHashMap

object HeyArty {
    private const val PREFS = "hey_arty"
    private const val PREF_ON = "on"
    private const val FOLDER = "voice-id"
    private const val PRINT_FILE = "voice-print.json"
    private val talkingParts = ConcurrentHashMap.newKeySet<String>()
    private var ownVoice: OwnVoice? = null

    @Volatile var isArtyOnScreen = false
    var status by mutableStateOf(HeyArtyWords.OFF)

    val isArtyTalking: Boolean get() = talkingParts.isNotEmpty()

    fun setTalking(part: String, isTalking: Boolean) {
        if (isTalking) talkingParts += part else talkingParts -= part
    }

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun isOn(context: Context): Boolean = prefs(context).getBoolean(PREF_ON, false)

    fun setOn(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(PREF_ON, on).apply()
        if (on) return startWhileOpen(context)
        status = HeyArtyWords.OFF
        context.stopService(Intent(context, NameService::class.java))
    }

    fun mayListen(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    fun startWhileOpen(context: Context) {
        if (!isOn(context)) return
        if (!mayListen(context)) {
            status = HeyArtyWords.NEEDS_MICROPHONE
            return
        }
        if (!NameNotices.canShowListening(context)) {
            status = HeyArtyWords.NEEDS_NOTICE
            return
        }
        try {
            context.startService(NameService.startIntent(context))
        } catch (error: IllegalStateException) {
            Log.w("Arty", "couldn't start listening for the name", error)
            NameNotices.tellNotListening(context)
        }
    }

    fun tellAfterRestart(context: Context) {
        if (isOn(context)) NameNotices.tellNotListening(context)
    }

    private fun folder(context: Context) = File(context.noBackupFilesDir, FOLDER)

    fun voiceModelFile(context: Context) = VoiceModelFile(folder(context))

    @Synchronized
    fun ownVoice(context: Context): OwnVoice = ownVoice ?: folder(context.applicationContext).let { folder ->
        folder.mkdirs()
        OwnVoice(VoiceFile(File(folder, PRINT_FILE))) { OnnxModels.voice.of(VoiceModelFile(folder)) }
    }.also { ownVoice = it }
}
