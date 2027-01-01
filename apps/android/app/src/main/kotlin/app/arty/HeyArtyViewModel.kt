package app.arty

import android.app.Application
import android.net.Uri
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import app.arty.core.ArtyException
import app.arty.core.HeyArtyWords
import app.arty.core.KeptVoiceModel
import app.arty.core.OwnVoiceWords
import app.arty.core.SentenceRecorder
import app.arty.core.SpeakerModel
import app.arty.core.VoiceLesson
import app.arty.core.VoiceModelDownload
import app.arty.wake.HeyArty
import app.arty.wake.OnnxModels
import app.arty.wake.PhoneMicrophone
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException
import java.io.InputStream

data class OwnVoiceView(
    val isOn: Boolean = false,
    val isKept: Boolean = false,
    val hasModel: Boolean = false,
    val note: String? = null,
    val sentence: String? = null,
    val isWorking: Boolean = false,
    val said: String? = null,
    val fetched: Long? = null,
    val isOnWifi: Boolean = false,
)

class HeyArtyViewModel @JvmOverloads constructor(
    application: Application,
    private val voiceModel: KeptVoiceModel = OnnxModels.voice,
    private val askForModel: (VoiceModelDownload) -> Unit = { newArtyClient(application).speakerModel(it) },
    workedIn: CoroutineScope? = null,
) : AndroidViewModel(application) {
    private val modelFile = HeyArty.voiceModelFile(application)
    private val voice = HeyArty.ownVoice(application)
    private var lesson: VoiceLesson? = null
    private val scope by lazy { workedIn ?: viewModelScope }
    private var work: Job? = null
    private var isTakingAModel = false
    var isOn by mutableStateOf(HeyArty.isOn(application)); private set
    @Volatile private var keepsFetching = true
    var ownVoice by mutableStateOf(OwnVoiceView()); private set
    var fetched by mutableStateOf<Long?>(null); private set
    var isOnWifi by mutableStateOf(false); private set

    init {
        show(null)
    }

    fun refresh() {
        isOn = HeyArty.isOn(getApplication())
        if (!isOn && lesson != null) stopLesson()
        isOnWifi = isOnWifi(getApplication())
    }

    fun switch(on: Boolean) {
        if (!on) stopLesson()
        isOn = on
        HeyArty.setOn(getApplication(), on)
    }

    fun microphoneRefused() {
        HeyArty.status = HeyArtyWords.NEEDS_MICROPHONE
    }

    fun followOnlyMe(on: Boolean) = show(saving { voice.switch(on, modelFile.isHere) })

    fun forgetVoice() {
        stopLesson()
        show(saving {
            voice.forget()
            null
        })
    }

    fun takeModel(source: Uri) = takeModelFrom { getApplication<Application>().contentResolver.openInputStream(source) }

    internal fun takeModelFrom(open: () -> InputStream?) = busy(isTaking = true) {
        val taken = try {
            open()?.use(modelFile::take) ?: false
        } catch (error: IOException) {
            Log.w("Arty", "couldn't copy the voice model", error)
            false
        }
        if (taken) null else OwnVoiceWords.WRONG_FILE
    }

    fun fetchModel() {
        if (ownVoice.isWorking || fetched != null) return
        fetched = 0
        keepsFetching = true
        show(null)
        viewModelScope.launch {
            val said = withContext(Dispatchers.IO) { fetchedOrWhyNot() }
            fetched = null
            show(said.takeIf { keepsFetching })
        }
    }

    internal fun fetchedOrWhyNot(): String? = try {
        modelFile.fetch({ keepsFetching }, { fetched = it }, askForModel)
    } catch (error: ArtyException) {
        error.message
    } catch (error: IOException) {
        Log.w("Arty", "couldn't keep the voice model", error)
        OwnVoiceWords.COULD_NOT_SAVE
    }

    fun stopFetching() {
        keepsFetching = false
    }

    fun deleteModel() {
        if (ownVoice.isWorking || voice.isOn) return
        stopLesson()
        voiceModel.forget()
        modelFile.delete()
        show(null)
    }

    override fun onCleared() = stopFetching()

    fun beginLesson() = busy {
        val model = openModel() ?: return@busy OwnVoiceWords.NO_MODEL
        lesson = VoiceLesson(model)
        null
    }

    private fun openModel(): SpeakerModel? = voiceModel.of(modelFile)

    fun readSentence() {
        val open = lesson ?: return
        busy {
            val sound = SentenceRecorder.record(PhoneMicrophone()) { !isActive } ?: return@busy HeyArtyWords.MICROPHONE_BUSY
            val problem = open.take(sound)
            sound.fill(0)
            problem ?: if (open.isDone) learn(open) else null
        }
    }

    private fun learn(done: VoiceLesson): String {
        lesson = null
        return saving { voice.learn(done.sentences) } ?: OwnVoiceWords.LEARNED
    }

    fun stopLesson() {
        if (!isTakingAModel) work?.cancel()
        lesson = null
        show(null)
    }

    private fun saving(change: () -> String?): String? = try {
        change()
    } catch (error: IOException) {
        Log.w("Arty", "couldn't change the taught voice", error)
        OwnVoiceWords.COULD_NOT_SAVE
    }

    private fun busy(isTaking: Boolean = false, step: CoroutineScope.() -> String?) {
        if (ownVoice.isWorking || fetched != null) return
        isTakingAModel = isTaking
        ownVoice = ownVoice.copy(isWorking = true, said = null)
        work = scope.launch {
            val said = withContext(Dispatchers.IO, step)
            isTakingAModel = false
            show(said)
        }
    }

    private fun show(said: String?) {
        ownVoice = OwnVoiceView(voice.isOn, voice.isKept, modelFile.isHere, voice.whyNotOn(modelFile.isHere), lesson?.sentence, isWorking = isTakingAModel, said = said)
    }
}
