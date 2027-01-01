package app.arty.core

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.io.IOException

class VoiceSaved(val isOn: Boolean = false, val taught: VoicePrint? = null)

class VoiceFile(private val file: File) {
    private val staged = File(file.path + ".new")

    fun load(): VoiceSaved {
        if (!file.exists()) return VoiceSaved()
        val saved = JSONObject(file.readText())
        val vector = saved.getJSONArray("vector").let { list -> DoubleArray(list.length()) { list.getDouble(it) } }
        if (SpeakerMatch.unit(vector) == null) throw JSONException("the saved voice is damaged")
        return VoiceSaved(saved.getBoolean("on"), VoicePrint(saved.getString("model"), vector))
    }

    fun save(isOn: Boolean, taught: VoicePrint) {
        staged.writeText(JSONObject().put("on", isOn).put("model", taught.model).put("vector", JSONArray(taught.vector.toList())).toString())
        if (!staged.renameTo(file)) throw IOException("the taught voice could not be saved")
    }

    fun forget() {
        staged.delete()
        if (file.exists() && !file.delete()) throw IOException("the taught voice could not be deleted")
    }
}

class OwnVoice(private val file: VoiceFile, private val openModel: () -> SpeakerModel?) {
    @Volatile private var isUnreadable = false
    @Volatile private var saved = VoiceSaved()

    init {
        try {
            saved = file.load()
        } catch (_: IOException) {
            isUnreadable = true
        } catch (_: JSONException) {
            isUnreadable = true
        }
    }

    val isTaught: Boolean get() = saved.taught != null
    val isKept: Boolean get() = isTaught || isUnreadable
    val isOn: Boolean get() = saved.isOn || isUnreadable

    fun whyNotOn(hasModel: Boolean): String? = when {
        isUnreadable -> OwnVoiceWords.UNREADABLE
        !hasModel -> OwnVoiceWords.NO_MODEL
        saved.taught == null -> OwnVoiceWords.NOT_TAUGHT
        saved.taught?.model != SpeakerModelCard.NAME -> OwnVoiceWords.OTHER_MODEL
        else -> null
    }

    fun switch(on: Boolean, hasModel: Boolean): String? {
        if (on || isUnreadable) whyNotOn(hasModel)?.let { return it }
        saved.taught?.let { keep(on, it) }
        return null
    }

    fun verdict(voice: ShortArray): VoiceVerdict {
        if (isUnreadable || saved.taught == null) return VoiceVerdict.NotSure
        val model = openModel() ?: return VoiceVerdict.NotSure
        return SpeakerMatch.decide(saved.taught, model.listen(voice), SpeakerModelCard.LEVELS, SpeakerModelCard.NAME)
    }

    fun learn(sentences: List<VoiceHeard>): String? {
        val taught = SpeakerMatch.printFrom(sentences, SpeakerModelCard.LEVELS, SpeakerModelCard.NAME)
        if (taught == null || !SpeakerMatch.knowsItsOwn(sentences, SpeakerModelCard.LEVELS, SpeakerModelCard.NAME)) return OwnVoiceWords.NOT_CLEAR
        if (!SpeakerMatch.sentencesAgree(sentences, SpeakerModelCard.LEVELS)) return OwnVoiceWords.NOT_ALIKE
        keep(isOn, taught)
        return null
    }

    fun forget() {
        file.forget()
        saved = VoiceSaved()
        isUnreadable = false
    }

    private fun keep(isOn: Boolean, taught: VoicePrint) {
        file.save(isOn, taught)
        saved = VoiceSaved(isOn, taught)
        isUnreadable = false
    }
}

class VoiceLesson(private val model: SpeakerModel) {
    private val heard = mutableListOf<VoiceHeard>()
    val sentences: List<VoiceHeard> get() = heard
    val isDone: Boolean get() = heard.size == OwnVoiceWords.SENTENCES.size
    val sentence: String get() = OwnVoiceWords.SENTENCES[heard.size]

    fun take(samples: ShortArray): String? {
        val sentence = model.listen(samples)
        val problem = when {
            !SpeakerMatch.isLongEnough(sentence, SpeakerModelCard.LEVELS) -> OwnVoiceWords.TOO_SHORT
            !SpeakerMatch.isClearEnough(sentence) -> OwnVoiceWords.TOO_NOISY
            heard.isNotEmpty() && !SpeakerMatch.fitsWith(heard, sentence, SpeakerModelCard.LEVELS) -> OwnVoiceWords.ANOTHER_VOICE
            else -> null
        }
        if (problem == null) heard += sentence
        return problem
    }
}

object OwnVoiceWords {
    const val TITLE = "Only my voice"
    const val WHAT_IT_DOES = "Off by default. Teach this phone your voice with five sentences, and \"Hey Arty\" then works only in that voice."
    const val LONGER_SENTENCE = "The name alone is too short to tell a voice, so say it in a whole sentence of two seconds or more, such as " +
        "\"Hey Arty, I have a question for you about tomorrow.\" Arty then asks what you want."
    const val NOT_A_PASSWORD = "A voice is not a password: a recording can fool it. The microphone button and typing work for anyone who holds the unlocked phone, as before."
    const val SENTENCES_ARE_NOT_CHECKED = "The phone can't check that you read the right words, only that it is one clear voice each time."
    const val NEVER_KEPT = "Your sentences are never kept. What stays is one list of numbers, on this phone only."
    const val NO_MODEL = "This phone can't check voices yet: the voice model isn't on it."
    const val NOT_TAUGHT = "Teach this phone your voice first."
    const val OTHER_MODEL = "The voice model has changed since you taught your voice. Teach it again."
    const val UNREADABLE = "The saved voice can't be read, so the check stays on and \"Hey Arty\" follows nobody. Teach it again, or forget it to go without the check."
    const val NOT_CLEAR = "The sentences weren't clear enough to know your voice again, so nothing changed."
    const val NOT_ALIKE = "The sentences didn't sound enough like each other, so nothing changed. Teach it again in your normal voice."
    const val TOO_SHORT = "That was too short. Please read the whole sentence."
    const val TOO_NOISY = "There was too much noise behind your voice. Please read it again."
    const val ANOTHER_VOICE = "That sounded like someone else. Please read it again."
    const val LEARNED = "This phone knows your voice now. The switch above turns the check on or off."
    const val COULD_NOT_SAVE = "That couldn't be saved, so nothing changed."
    const val WRONG_FILE = "That is not the voice model Arty was measured with, so it wasn't kept."
    const val HOW_TO_GET_THE_MODEL = "The voice model (29 MB) isn't part of the app. This phone can fetch it from your own Arty and checks that it is exactly the right file. If that breaks off, it goes on where it stopped."
    const val ON_WIFI = "This phone is on Wi-Fi now."
    const val NOT_ON_WIFI = "This phone is not on Wi-Fi now, so this can use 29 MB of your mobile data."
    const val FETCH = "Fetch the voice model (29 MB)"
    const val STOP_FETCHING = "Stop fetching"
    const val PICK = "Pick it from a file"
    const val HOW_TO_PICK = "Or pick the file yourself: on a computer run \"bash voice/fetch-models.sh --voice-id <folder>\" from Arty's code and copy ${SpeakerModelCard.FILE} from the folder voice-id to this phone."
    const val DELETE_MODEL = "Delete the voice model (frees 29 MB)"
    const val SWITCH_OFF_TO_DELETE = "To delete the voice model (29 MB), switch off \"Follow only my voice\" first."
    const val NO_SPACE = "There isn't enough free space on this phone for the voice model (29 MB)."
    const val BROKE_OFF = "The download broke off. Tap again and it goes on where it stopped."
    const val NONE_THERE = "Your Arty has no voice model yet. Whoever runs it can add one, or you pick the file yourself."
    const val OLDER_ARTY = "Your Arty can't send the voice model yet. Update it, or pick the file yourself."
    const val ANOTHER_MODEL_THERE = "Your Arty has another voice model than the one this app was measured with, so nothing was fetched."
    const val SAY_IT_AGAIN = "I'm not sure that's you. Say it again in a longer sentence, or tap the microphone."
    const val ONLY_THE_TAUGHT_VOICE = "Sorry, I only follow the voice I was taught. The microphone button works for anyone."
    val SENTENCES = listOf(
        "The kettle takes about three minutes to boil when it is full of cold water.",
        "I usually walk to the station along the river if the weather is dry.",
        "My favourite soup has carrots, lentils and a little bit of ginger in it.",
        "The garden gate squeaks loudly every time the wind blows from the west.",
        "On Thursday I have to call the dentist before I go out for lunch.",
    )

    fun fetched(bytes: Long): String = "Fetched ${bytes / BYTES_PER_MB} of 29 MB"

    private const val BYTES_PER_MB = 1_000_000L

    fun insteadOfListening(verdict: VoiceVerdict, hasModel: Boolean): String? = when {
        verdict == VoiceVerdict.Same -> null
        !hasModel -> NO_MODEL
        verdict == VoiceVerdict.Different -> ONLY_THE_TAUGHT_VOICE
        else -> SAY_IT_AGAIN
    }
}
