package app.arty

import android.app.Application
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.SystemClock
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.webkit.MimeTypeMap
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import android.util.Log
import app.arty.core.Announcement
import app.arty.core.AppUpdate
import app.arty.core.AppUpdateNotice
import app.arty.core.Attachment
import app.arty.core.ArtyException
import app.arty.core.ArtyTask
import app.arty.core.Cancellable
import app.arty.core.CalendarEvent
import app.arty.core.CheckIn
import app.arty.core.CheckInStart
import app.arty.core.CheckIns
import app.arty.core.ChatIds
import app.arty.core.ChatJob
import app.arty.core.ConfidenceSetting
import app.arty.core.DrawnPicture
import app.arty.core.Delivery
import app.arty.core.Handover
import app.arty.core.Outbox
import app.arty.core.ScreenPlan
import app.arty.core.ScreenReport
import app.arty.core.ScreenReading
import app.arty.core.ScreenReadings
import app.arty.core.Snooze
import app.arty.core.SnoozeChoice
import app.arty.core.SnoozeRefused
import app.arty.core.ForgetWindow
import app.arty.core.HeldItem
import app.arty.core.HeldSnapshot
import app.arty.core.HeldView
import app.arty.core.InFlight
import app.arty.core.LearnedFeed
import app.arty.core.NoticeGate
import app.arty.core.WaitCheck
import app.arty.core.Problem
import app.arty.core.HeldWatcher
import app.arty.core.LaterItem
import app.arty.core.LaterJob
import app.arty.core.LiveCamera
import app.arty.core.LiveCameraState
import app.arty.core.LiveCameraWords
import app.arty.core.LiveLens
import app.arty.core.LivePage
import app.arty.core.LiveSending
import app.arty.core.SignRoom
import app.arty.core.SmallPicture
import app.arty.core.withLiveLine
import app.arty.core.ShareLink
import app.arty.core.ShareView
import app.arty.core.LearnedFact
import app.arty.core.Ratings
import app.arty.core.ReplyMode
import app.arty.core.ReplySteps
import app.arty.core.Timeline
import app.arty.core.RatingOutcome
import app.arty.core.UndoEntry
import app.arty.core.UndoList
import app.arty.core.UndoOutcome
import app.arty.core.UndoPage
import app.arty.core.WaitNote
import app.arty.core.Lecture
import app.arty.lectures.LectureRecorder
import app.arty.core.ChatMessage
import app.arty.core.AnswerWait
import app.arty.core.ChatWait
import app.arty.core.MemoryEntity
import app.arty.core.MemoryText
import app.arty.core.MemoryOrigins
import app.arty.core.MemoryTextDoc
import app.arty.core.MemoryTextSave
import app.arty.core.MemoryVersion
import app.arty.core.MemoryWarning
import app.arty.core.ModelOption
import app.arty.core.Schedule
import app.arty.core.SpeechQueue
import app.arty.core.VoiceChoice
import app.arty.core.Spoken
import app.arty.core.SpokenTurn
import app.arty.core.TurnReport
import app.arty.core.TurnStatus
import app.arty.core.batteryNote
import app.arty.core.recentWindow
import app.arty.core.sentSeconds
import app.arty.core.withDeviceNote
import app.arty.core.withScreenNote
import app.arty.data.Conversation
import app.arty.data.ConversationStore
import app.arty.data.MessagePatch
import app.arty.data.Retries
import app.arty.phone.InstalledApp
import app.arty.phone.PhoneRequests
import app.arty.phone.ScreenService
import app.arty.phone.ScreenSwitch
import app.arty.phone.startWork
import app.arty.data.MessageIdentity
import app.arty.data.identity
import app.arty.data.StoredMessage
import app.arty.notify.Announcements
import app.arty.notify.CheckInCalls
import app.arty.notify.LiveConnection
import app.arty.core.PhoneAction
import app.arty.core.PhonePower
import app.arty.core.ArtyClient
import app.arty.phone.PhoneCamera
import app.arty.phone.PhoneSenses
import app.arty.ui.ArtyMedia
import app.arty.ui.PhoneEar
import app.arty.ui.speakableText
import app.arty.wake.HeyArty
import app.arty.widget.ArtyWidget
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.time.ZoneId
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID

/** A file picked for the next message. [attachment] is set once it has uploaded; [error] if that failed. */
data class PendingFile(val key: String, val name: String, val attachment: Attachment? = null, val error: String? = null) {
    val uploading: Boolean get() = attachment == null && error == null
}

private const val UNKNOWN_READING = -1

private fun powerOf(status: Int, plugged: Int): PhonePower? = when (status) {
    BatteryManager.BATTERY_STATUS_CHARGING -> PhonePower.CHARGING
    BatteryManager.BATTERY_STATUS_FULL -> if (plugged < 0) null else if (plugged > 0) PhonePower.CHARGING else PhonePower.ON_BATTERY
    BatteryManager.BATTERY_STATUS_DISCHARGING, BatteryManager.BATTERY_STATUS_NOT_CHARGING ->
        if (plugged > 0) PhonePower.PLUGGED_IN else PhonePower.ON_BATTERY
    else -> null
}

internal fun batteryNoteOf(state: Intent?): String {
    fun read(name: String) = state?.getIntExtra(name, UNKNOWN_READING) ?: UNKNOWN_READING
    val level = read(BatteryManager.EXTRA_LEVEL)
    val scale = read(BatteryManager.EXTRA_SCALE)
    val power = powerOf(read(BatteryManager.EXTRA_STATUS), read(BatteryManager.EXTRA_PLUGGED))
    if (level < 0 || scale <= 0 || power == null) return ""
    return batteryNote(level * 100 / scale, power)
}

/** Everything the screens show, and every action they can take. Network calls run on the IO dispatcher. */
class ArtyViewModel(application: Application) : AndroidViewModel(application) {
    private companion object {
        const val HISTORY_MESSAGES = 14 // sent with each message: 14 to 21 (see recentWindow)
        const val HISTORY_STEP = 8
        const val GIVE_UP_MS = 20 * 60 * 1000L
        const val LATER_KEY = "later"
        const val TALKING_IN_THE_CHAT = "chat"
        const val UNDO_KEY = "undo"
        const val CHECK_IN_CHAT_TITLE = "Check-in"
        private const val TAG_VOICE = "ArtyVoice"
        const val NO_READ_ALOUD = "Read-aloud isn't available: install or enable a text-to-speech engine in Android settings."
        const val NOT_FOUND = 404
        const val PREFS = "arty"
        const val PREF_AUTO_SPEAK = "autoSpeak"
        const val PREF_REPLY_MODE = "replyMode"
        const val PREF_CONFIDENCE_ON = "confidenceOn"
        const val PREF_CONFIDENCE_PERCENT = "confidencePercent"
        const val PREF_LAST_CHAT = "lastChat"
        const val PREF_MODEL_CHOICE = "modelChoice"
        const val PREF_UPDATE_CHECK = "updateCheck"
        const val PREF_DISMISSED_UPDATE = "dismissedUpdate"
        const val LOG_TAG = "Arty"
        const val ANNOUNCEMENT_WAIT_SECONDS = 50
        const val CALENDAR_DAYS = 60
        const val ANNOUNCEMENT_RETRY_MS = 30_000L
        const val PREF_LAST_SEEN_UPDATE = "lastSeenUpdate"
        const val MAX_UPDATES = 100
        const val MEDIA_FOLDER = "arty-media"
        const val MEDIA_CACHE_BYTES = 300L * 1024 * 1024
        const val CALL_INSTRUCTIONS = "The user is on a voice call with you and hears your reply read aloud. Answer in one to three short, " +
            "natural spoken sentences. No lists, headings, markdown, emoji or links unless they ask for them."
    }

    private val client = newArtyClient(application)
    @OptIn(ExperimentalCoroutinesApi::class)
    private val heldContext = Dispatchers.IO.limitedParallelism(1)
    private val heldWatcher = HeldWatcher(
        read = { client.held() },
        onChange = { snapshot -> viewModelScope.launch(Dispatchers.Main) { held = snapshot } },
        schedule = { delayMs, work ->
            val timer = viewModelScope.launch(heldContext) { delay(delayMs); work() }
            Cancellable { timer.cancel() }
        },
    )
    var isSignRoomTaken by mutableStateOf(false); private set
    val signRoom = SignRoom(
        schedule = { delayMs, work ->
            val timer = viewModelScope.launch { delay(delayMs); work() }
            Cancellable { timer.cancel() }
        },
        onChange = { isTaken ->
            isSignRoomTaken = isTaken
            Announcements.isQuiet = isTaken
        },
    )
    private val phone = PhoneSenses(application)
    private val lens = LiveLens(PhoneCamera(application), phone::clockMs)
    val live = LiveCamera(
        brain = client,
        eye = lens,
        ear = PhoneEar(application),
        phone = phone,
        page = LiveOnPage(),
        room = signRoom,
        inBackground = { work -> viewModelScope.launch(Dispatchers.IO) { work() } },
        onMain = { work -> viewModelScope.launch(Dispatchers.Main) { work() } },
        schedule = { delayMs, work ->
            val timer = viewModelScope.launch { delay(delayMs); work() }
            Cancellable { timer.cancel() }
        },
    )
    private inner class LiveOnPage : LivePage {
        override fun show(state: LiveCameraState) { liveState = state }
        override fun showPreview(picture: SmallPicture?) {
            livePreview = picture?.let { Bitmap.createBitmap(it.colours, it.width, it.height, Bitmap.Config.ARGB_8888).asImageBitmap() }
        }
        override fun showWords(words: String?) { liveWords = words }
        override fun say(notice: String) { this@ArtyViewModel.notice = notice }
        override fun hush() = stopTheAnswer()
        override fun openChat(): String? = ChatIds.plain(current.id)
        override fun addLine(text: String) = keepLiveLine(text)
        override fun send(heard: String, sending: LiveSending) { this@ArtyViewModel.send(heard, spoken = true, heardIn = sending) }
    }
    var liveState by mutableStateOf(LiveCameraState()); private set
    var liveWords by mutableStateOf<String?>(null); private set
    var livePreview by mutableStateOf<ImageBitmap?>(null); private set
    var isLiveOffered by mutableStateOf(false); private set
    private val inFlight = InFlight<String>()
    private val store = ConversationStore(application.filesDir)
    private val prefs = application.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    var conversations by mutableStateOf<List<Conversation>>(emptyList()); private set
    var current by mutableStateOf(Conversation()); private set
    var models by mutableStateOf<List<ModelOption>>(emptyList()); private set
    var thinkingSince by mutableStateOf<Long?>(null); private set
    var thinkingPick by mutableStateOf<TurnReport?>(null); private set
    /** The reply's first sentences, shown (and read out, when replies are spoken) while Arty writes the rest. */
    var partialReply by mutableStateOf<String?>(null); private set
    private var spokenEarly = ""
    var busyLine by mutableStateOf<String?>(null); private set
    var liveSteps by mutableStateOf<Timeline?>(null); private set
    var countedFrom by mutableStateOf<Long?>(null); private set
    val openedSteps = OpenedSteps(client::stepDetails, client::stepSentences)
    var autoSpeak by mutableStateOf(prefs.getBoolean(PREF_AUTO_SPEAK, false)); private set
    private var askedThinking = false
    var replyMode by mutableStateOf(ReplyMode.stored(prefs.getString(PREF_REPLY_MODE, null))); private set
    var confidenceOn by mutableStateOf(prefs.getBoolean(PREF_CONFIDENCE_ON, false)); private set
    var confidencePercent by mutableStateOf(
        ConfidenceSetting.storedPercent(prefs.getInt(PREF_CONFIDENCE_PERCENT, ConfidenceSetting.DEFAULT_PERCENT))); private set
    var held by mutableStateOf(HeldSnapshot(emptyList(), 0L)); private set
    var modelsKnown by mutableStateOf(false); private set
    var foreground by mutableStateOf(true); private set
    var waitNote by mutableStateOf<String?>(null); private set
    var draft by mutableStateOf("")
    var notice by mutableStateOf<String?>(null)
    /** A saved download the notice can offer to open. */
    var noticeFile by mutableStateOf<Uri?>(null)
    val pendingFiles = mutableStateListOf<PendingFile>()
    /** A call or text to open now (see PhoneActionHandler): from a reply that just came in, or its button. */
    val phoneRequests = PhoneRequests()

    fun openPhoneAction(action: PhoneAction) {
        if (action.kind == PhoneAction.CAMERA) return requestPhoto(action)
        startOnThePhone(action)
    }

    private fun startOnThePhone(action: PhoneAction) {
        phoneRequests.take(action)?.let { notice = it }
    }

    private var screenChatId: String? = null
    private val screenReadings = ScreenSwitch.readings

    fun screenReadingOf(plan: ScreenPlan): ScreenReading? = screenReadings.of(plan, current.id, SystemClock.elapsedRealtime())

    suspend fun workScreen(plan: ScreenPlan, app: InstalledApp, isStillOpen: () -> Boolean) {
        val chatId = current.id
        startWork({ ScreenSwitch.factsOf(getApplication(), app) }, isStillOpen) { facts ->
            val card = screenReadings.useFor(plan, app.packageName, chatId, SystemClock.elapsedRealtime())
            if (card == null) {
                askToLookAgain(plan)
                return@startWork null
            }
            screenChatId = chatId
            ScreenService.start(plan, facts, card.shownBefore, ::tellWhatTheScreenShowed)
        }?.let { notice = it }
    }

    fun askToLookAgain(plan: ScreenPlan) {
        if (thinkingSince != null || heldMessage() != null) {
            notice = ScreenReadings.OUT_OF_DATE
            return
        }
        sayForTheScreen(ScreenReadings.askToLookAgain(plan.app))
    }

    private fun tellWhatTheScreenShowed(report: ScreenReport) {
        val reading = screenReadings.keep(report, screenChatId.orEmpty(), SystemClock.elapsedRealtime())
        val isBusy = current.id != screenChatId || thinkingSince != null || heldMessage() != null
        if (report.isInterrupted || isBusy) {
            notice = report.inTheChat()
            return
        }
        sayForTheScreen(report.inTheChat(), report.note(reading?.number))
    }

    private fun sayForTheScreen(words: String, note: String = "") {
        val turnId = UUID.randomUUID().toString()
        screenReadings.keepNote(turnId, note)
        update(current.copy(messages = current.messages +
            StoredMessage("user", words, System.currentTimeMillis(), turnId = turnId, delivery = Delivery.SENDING, isTyped = false)))
        startTurn()
    }

    var photoRequests by mutableStateOf(0); private set
    private var photoAskedFor: PhoneAction? = null

    fun requestPhoto(action: PhoneAction? = null) {
        photoAskedFor = action
        photoRequests++
    }

    fun attachPhoto(photo: Uri) {
        attach(listOf(photo))
        draft = PhoneAction.photoQuestion(photoAskedFor, draft)
        photoAskedFor = null
    }

    fun photoNotTaken() {
        photoAskedFor = null
    }

    /** Bumped to bring the Chat tab to the front (something was shared into Arty). */
    var chatRequests by mutableStateOf(0); private set

    fun showChat() {
        chatRequests++
    }

    var tasksRequests by mutableStateOf(0); private set
    /** Bumped to start listening for a message (the widget's Talk button). */
    var voiceRequests by mutableStateOf(0); private set

    fun showTasks() {
        tasksRequests++
        refreshTasks()
    }

    fun requestVoice() {
        showChat()
        voiceRequests++
    }

    private var following: Job? = null
    var instantNotifications by mutableStateOf(LiveConnection.enabled(application)); private set
    private var onScreen = true

    fun toggleInstantNotifications() {
        instantNotifications = !instantNotifications
        LiveConnection.setEnabled(getApplication(), instantNotifications)
        setOnScreen(true)
    }

    /** While the app is on screen, follows Arty's announcements live; in the background the 15-minute check does it. */
    fun setOnScreen(onScreen: Boolean) {
        this.onScreen = onScreen
        foreground = onScreen
        watchHeld { setForeground(onScreen) }
        if (onScreen) Announcements.clearReply(getApplication())
        if (onScreen) offerLive()
        following?.cancel()
        // With instant notifications on, the live connection already follows the feed.
        following = if (!onScreen || instantNotifications) null else viewModelScope.launch(Dispatchers.IO) {
            while (true) {
                try {
                    Announcements.check(getApplication(), client, ANNOUNCEMENT_WAIT_SECONDS)
                } catch (error: ArtyException) {
                    delay(ANNOUNCEMENT_RETRY_MS)
                }
            }
        }
    }
    val canSend: Boolean get() = thinkingSince == null && pendingFiles.none { it.uploading } &&
        (draft.isNotBlank() || pendingFiles.any { it.attachment != null })

    var tasks by mutableStateOf<List<ArtyTask>>(emptyList()); private set
    var schedules by mutableStateOf<List<Schedule>>(emptyList()); private set
    var memory by mutableStateOf<List<MemoryEntity>>(emptyList()); private set
    var memoryOrigins by mutableStateOf(MemoryOrigins()); private set
    var learned by mutableStateOf<List<LearnedFact>>(emptyList()); private set
    var learnedNext by mutableStateOf<Int?>(null); private set
    var learnedFailed by mutableStateOf(false); private set
    private val learnedFeed = LearnedFeed { offset -> client.learnedFacts(offset) }
    private val quietNotices = NoticeGate()
    private val waitCheck = WaitCheck()
    private var waitCheckJob: Job? = null
    var later by mutableStateOf<List<LaterItem>>(emptyList()); private set
    var laterJobs by mutableStateOf<List<LaterJob>>(emptyList()); private set
    var shares by mutableStateOf<List<ShareLink>>(emptyList()); private set
    var madeShares by mutableStateOf<Map<String, ShareLink>>(emptyMap()); private set
    var calendar by mutableStateOf<List<CalendarEvent>>(emptyList()); private set
    var lectures by mutableStateOf<List<Lecture>>(emptyList()); private set
    /** The lecture being read (with its notes and transcript), or null for the list. */
    var openedLecture by mutableStateOf<Lecture?>(null); private set
    var sendingLecture by mutableStateOf(false); private set
    var loading by mutableStateOf(false); private set

    /** A hands-free voice call is open (see CallScreen). */
    var inCall by mutableStateOf(false); private set
    /** Read-aloud is playing; a call listens again once it stops. */
    var speaking by mutableStateOf(false); private set

    private var waitJob: Job? = null
    private var outboxJob: Job? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    private var speakNextReply = false
    private var ttsReady = false
    private var ttsAnswered = false
    private var sayOnceReady: Spoken? = null
    private val speech = SpeechQueue()
    private var isNewAnswer = true
    private val serverVoice = ServerVoice(viewModelScope, ::soundOf, SoundPlayer::play, ::sayInstead, { ttsReady && tts.isSpeaking }, ::finishedSpeaking)
    var voiceChoice by mutableStateOf<VoiceChoice?>(null); private set
    private var utterances = 0
    @Volatile private var lastUtterance = ""
    private lateinit var tts: TextToSpeech

    init {
        tts = TextToSpeech(application) { status ->
            ttsReady = status == TextToSpeech.SUCCESS
            if (ttsReady) {
                tts.language = Locale.UK
                tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) = Unit
                    override fun onDone(utteranceId: String?) = finishedSpeaking(utteranceId)
                    override fun onStop(utteranceId: String?, interrupted: Boolean) = finishedSpeaking(utteranceId)
                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) = finishedSpeaking(utteranceId)
                })
            }
            ttsAnswered = true
            sayOnceReady?.let { say(it, TextToSpeech.QUEUE_FLUSH) }
            sayOnceReady = null
        }
        conversations = store.list()
        current = Conversation(model = newChatModel())
        val last = prefs.getString(PREF_LAST_CHAT, null)?.let(store::load) ?: conversations.firstOrNull()
        if (last != null) open(last)
        refreshModels()
        refreshVoiceChoice()
        watchNetwork()
        Connection.takeHeldDroppedNotice(application)?.let { notice = it }
    }

    // ---- chat ----

    fun send(text: String, spoken: Boolean = false, heardIn: LiveSending? = null) {
        val message = text.trim()
        if (thinkingSince != null || pendingFiles.any { it.uploading }) return
        Outbox.blockReason(heldMessage()?.delivery)?.let { notice = it; return }
        val attachments = pendingFiles.mapNotNull { it.attachment }
        if (message.isEmpty() && attachments.isEmpty()) return
        speakNextReply = spoken || autoSpeak
        draft = ""
        pendingFiles.clear()
        val title = if (current.messages.isEmpty()) message.ifEmpty { attachments.first().name }.take(Conversation.TITLE_LENGTH) else current.title
        val asked = StoredMessage("user", message, System.currentTimeMillis(), attachments = attachments, turnId = UUID.randomUUID().toString(),
            delivery = Delivery.SENDING)
        update(current.copy(title = title, messages = current.messages + asked))
        startTurn(heardIn)
    }

    private fun offerLive() = viewModelScope.launch {
        isLiveOffered = try {
            withContext(Dispatchers.IO) { client.liveCamera().isEnabled } && lens.sides().isNotEmpty()
        } catch (error: ArtyException) {
            false
        }
    }

    fun startLive() {
        ChatIds.plain(current.id)?.let(live::ask)
    }

    private fun keepLiveLine(text: String) {
        val line = StoredMessage("assistant", text, System.currentTimeMillis(), noRating = true)
        update(current.copy(messages = withLiveLine(current.messages, line, isLastOpen = thinkingSince != null || heldMessage() != null)))
    }

    // ---- files ----

    /** Uploads picked files straight away, so sending is instant. */
    fun attach(uris: List<Uri>) {
        val resolver = getApplication<Application>().contentResolver
        for (uri in uris) {
            val key = UUID.randomUUID().toString()
            var name = uri.lastPathSegment ?: "file"
            var size = -1L
            val mime = try {
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { cursor ->
                    if (cursor.moveToFirst()) {
                        cursor.getString(0)?.let { name = it }
                        if (!cursor.isNull(1)) size = cursor.getLong(1)
                    }
                }
                resolver.getType(uri) ?: "application/octet-stream"
            } catch (error: SecurityException) {
                pendingFiles += PendingFile(key, name, error = "Arty wasn't allowed to read it")
                notice = "$name: Arty wasn't allowed to read that file. Try sharing or attaching it again."
                continue
            }
            pendingFiles += PendingFile(key, name)
            viewModelScope.launch {
                val result = try {
                    PendingFile(key, name, attachment = withContext(Dispatchers.IO) { upload(uri, name, mime, size) })
                } catch (error: ArtyException) {
                    PendingFile(key, name, error = error.message ?: "Upload failed")
                } catch (error: java.io.IOException) {
                    PendingFile(key, name, error = "Couldn't read that file")
                } catch (error: SecurityException) {
                    PendingFile(key, name, error = "Arty wasn't allowed to read it")
                }
                val index = pendingFiles.indexOfFirst { it.key == key }
                if (index >= 0) pendingFiles[index] = result
                result.error?.let { notice = "$name: $it" }
            }
        }
    }

    private fun upload(uri: Uri, name: String, mime: String, knownSize: Long): Attachment {
        val resolver = getApplication<Application>().contentResolver
        if (knownSize >= 0) {
            return resolver.openInputStream(uri)?.use { client.upload(name, mime, knownSize, it) } ?: throw java.io.IOException("unreadable")
        }
        // Some apps don't say how big a file is, and the upload needs an exact length: copy it first.
        val copy = File.createTempFile("upload", null, getApplication<Application>().cacheDir)
        try {
            resolver.openInputStream(uri)?.use { input -> FileOutputStream(copy).use { input.copyTo(it) } } ?: throw java.io.IOException("unreadable")
            return copy.inputStream().use { client.upload(name, mime, copy.length(), it) }
        } finally {
            copy.delete()
        }
    }

    fun removePending(file: PendingFile) {
        pendingFiles.removeAll { it.key == file.key }
    }

    private val mediaLock = Mutex()

    val media = object : ArtyMedia {
        override suspend fun file(link: String): File = mediaLock.withLock { withContext(Dispatchers.IO) { cachedMedia(link) } }
        override fun save(link: String) { download(link) }
        override suspend fun picture(id: String): DrawnPicture = withContext(Dispatchers.IO) { client.picture(id) }
        override suspend fun stopPicture(id: String) = withContext(Dispatchers.IO) { client.stopPicture(id) }
        override suspend fun pictureFile(id: String): File = mediaLock.withLock {
            withContext(Dispatchers.IO) { cachedFile(pictureCacheName(id)) { client.pictureImage(id, it) } }
        }
        override fun savePicture(picture: DrawnPicture) { saveFile(picture.fileName) { client.pictureImage(picture.id, it) } }
    }

    var pictureStatus by mutableStateOf(""); private set

    fun refreshPictureStatus() = viewModelScope.launch {
        pictureStatus = try {
            withContext(Dispatchers.IO) { client.pictureStatus() }
        } catch (error: ArtyException) {
            DrawnPicture.STATUS_UNKNOWN
        }
    }

    private fun pictureCacheName(id: String) = "picture-$id.png"

    private fun mediaFolder() = File(getApplication<Application>().cacheDir, MEDIA_FOLDER).apply { mkdirs() }

    private fun deletePictures(conversation: Conversation) {
        val ids = conversation.messages.mapNotNull { it.report?.pictureId }
        if (ids.isEmpty()) return
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    ids.forEach { File(mediaFolder(), pictureCacheName(it)).delete() }
                    ids.forEach(::deletePictureOnBrain)
                }
            } catch (error: ArtyException) {
                notice = "The chat is gone, but Arty couldn't be asked to delete its pictures: ${error.message}"
            }
        }
    }

    private fun deletePictureOnBrain(id: String) {
        try {
            client.deletePicture(id)
        } catch (error: ArtyException) {
            if (error.status != NOT_FOUND) throw error
        }
    }

    private fun cachedMedia(link: String): File {
        val key = link.substringAfter(ArtyClient.DOWNLOAD_PATH, link).substringBefore('?')
        val extension = key.substringAfterLast('.', "").lowercase().filter { it.isLetterOrDigit() }.take(5).ifEmpty { "bin" }
        val digest = MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).joinToString("") { "%02x".format(it) }
        return cachedFile("${digest.take(32)}.$extension") { client.download(link, it) }
    }

    private fun cachedFile(name: String, fetch: (OutputStream) -> Unit): File {
        val folder = mediaFolder()
        val file = File(folder, name)
        if (file.length() > 0) return file.also { it.setLastModified(System.currentTimeMillis()) }
        val partial = File(folder, "${file.name}.part")
        try {
            FileOutputStream(partial).use(fetch)
            if (!partial.renameTo(file)) throw java.io.IOException("couldn't store ${file.name}")
        } finally {
            partial.delete()
        }
        trimMediaCache(folder)
        return file
    }

    private fun trimMediaCache(folder: File) {
        var total = 0L
        for (file in folder.listFiles().orEmpty().sortedByDescending { it.lastModified() }) {
            total += file.length()
            if (total > MEDIA_CACHE_BYTES) file.delete()
        }
    }

    /** Saves a file Arty made (a link in its reply) to Downloads, then offers to open it. */
    fun download(link: String) = saveFile(ArtyClient.downloadName(link)) { client.download(link, it) }

    private fun saveFile(name: String, fetch: (OutputStream) -> Unit) = viewModelScope.launch {
        notice = "Downloading $name…"
        try {
            val saved = withContext(Dispatchers.IO) { saveToDownloads(name, fetch) }
            noticeFile = saved
            notice = "Saved to Downloads: $name"
        } catch (error: ArtyException) {
            notice = error.message
        } catch (error: java.io.IOException) {
            notice = "Couldn't save $name: ${error.message}"
        }
    }

    private fun saveToDownloads(name: String, fetch: (OutputStream) -> Unit): Uri? {
        val app = getApplication<Application>()
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase()) ?: "application/octet-stream"
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            // Android 9 has no Downloads collection; keep it in the app's own folder there.
            val folder = app.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: throw java.io.IOException("no storage")
            FileOutputStream(File(folder, name)).use(fetch)
            return null
        }
        val resolver = app.contentResolver
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, name)
            put(MediaStore.Downloads.MIME_TYPE, mime)
            put(MediaStore.Downloads.IS_PENDING, 1)
        }
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: throw java.io.IOException("Downloads is not available")
        try {
            resolver.openOutputStream(uri)?.use(fetch) ?: throw java.io.IOException("Downloads is not writable")
        } catch (error: Exception) {
            resolver.delete(uri, null, null)
            throw error
        }
        resolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
        return uri
    }

    /** Sends the conversation again after a failed reply. */
    fun retry() {
        if (thinkingSince != null) return
        update(current.copy(messages = Retries.afterFailedReply(current.messages, UUID.randomUUID().toString())))
        if (current.messages.lastOrNull()?.role == "user") startTurn()
    }

    private fun deviceNote(): String =
        batteryNoteOf(getApplication<Application>().registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)))

    private fun startTurn(heardIn: LiveSending? = null) {
        live.dropWords()
        val recent = recentWindow(current.messages.filterNot { it.failed }, HISTORY_MESSAGES, HISTORY_STEP) { it.role == "user" }
            .map { ChatMessage(it.role, it.content, it.attachments, sentSeconds(it.time), it.isTyped) }
        val noted = withDeviceNote(if (inCall) listOf(ChatMessage("system", CALL_INSTRUCTIONS)) + recent else recent, deviceNote())
        val history = withScreenNote(noted, screenReadings.noteOf(current.messages.lastOrNull()?.turnId))
        val mayTellApps = !inCall && ScreenSwitch.isReady(getApplication())
        thinkingSince = SystemClock.elapsedRealtime()
        turnChanged()
        noteWaitWhileSending()
        val turnMode = ReplyMode.forTurn(ReplyMode.shown(replyMode, thinkingAvailable), inCall)
        askedThinking = turnMode.thinks
        val conversationId = current.id
        val turnId = current.messages.lastOrNull()?.turnId
        val isSpoken = speakNextReply || inCall
        isNewAnswer = true
        val workApps = if (mayTellApps) ScreenSwitch.tickedNames(getApplication()) else null
        val liveSession = ChatIds.plain(conversationId)?.let(live::sessionFor)
        waitJob = viewModelScope.launch {
            val jobId = try {
                withContext(Dispatchers.IO) { client.startChat(history, current.model, ChatIds.plain(conversationId), turnMode,
                    ConfidenceSetting.forTurn(confidenceOn, confidencePercent), turnId, workApps, liveSession, heardIn, isSpoken) }
            } catch (error: ArtyException) {
                failStart(conversationId, error, mayGoLater = heardIn == null)
                return@launch
            }
            acknowledge(jobId, turnMode.thinks)
            try {
                awaitReply(conversationId, jobId)
            } catch (error: ArtyException) {
                finishTurn(conversationId, StoredMessage("assistant", error.message ?: "Something went wrong.", System.currentTimeMillis(), failed = true))
            }
        }
    }

    private fun heldMessage(): StoredMessage? = current.messages.lastOrNull()?.takeIf { it.delivery != null }

    private fun handoverOf(message: StoredMessage): Handover? = message.delivery?.let { Handover(it, message.attempts, message.retryAt, message.mayBeTaken) }

    private fun StoredMessage.withHandover(handover: Handover?) = copy(
        delivery = handover?.delivery, attempts = handover?.attempts ?: 0, retryAt = handover?.retryAt ?: 0L, mayBeTaken = handover?.mayBeTaken ?: false,
    )

    private fun withLastMessage(change: (StoredMessage) -> StoredMessage) =
        current.messages.mapIndexed { index, message -> if (index == current.messages.lastIndex) change(message) else message }

    private fun acknowledge(jobId: String, thinks: Boolean) {
        update(current.copy(messages = withLastMessage { if (it.role == "user") it.withHandover(null) else it }, pendingJobId = jobId, pendingThinking = thinks))
    }

    private fun failStart(conversationId: String, error: ArtyException, mayGoLater: Boolean) {
        val asked = current.messages.lastOrNull()
        val kind = Outbox.classifyFailure(error, System.currentTimeMillis() - (asked?.time ?: System.currentTimeMillis()), mayGoLater)
        if (kind == null || asked?.role != "user") {
            finishTurn(conversationId, StoredMessage("assistant", error.message ?: "Something went wrong.", System.currentTimeMillis(), failed = true))
            return
        }
        holdLastMessage(conversationId, kind, Outbox.refusalMayHaveBeenTaken(error))
    }

    private fun holdLastMessage(conversationId: String, kind: Delivery, mayBeTaken: Boolean = false) {
        if (current.id != conversationId) return
        update(current.copy(
            messages = withLastMessage { it.withHandover(Outbox.afterFailure(handoverOf(it), kind, System.currentTimeMillis(), mayBeTaken)) },
            pendingJobId = null, pendingThinking = false,
        ))
        thinkingSince = null
        turnChanged()
        thinkingPick = null
        clearLiveReply()
        scheduleOutbox()
    }

    private fun scheduleOutbox() {
        outboxJob?.cancel()
        val waiting = heldMessage()?.takeIf { it.delivery == Delivery.WAITING } ?: return
        outboxJob = viewModelScope.launch {
            val staleAt = Outbox.staleAt(handoverOf(waiting)!!, waiting.time)
            delay((minOf(waiting.retryAt, staleAt ?: Long.MAX_VALUE) - System.currentTimeMillis()).coerceAtLeast(0L))
            flushOutbox(force = false)
        }
    }

    private fun expireStaleHeld() {
        val held = heldMessage() ?: return
        val expired = Outbox.expireIfStale(handoverOf(held)!!, held.time, System.currentTimeMillis())
        if (expired.delivery != held.delivery) update(current.copy(messages = withLastMessage { it.withHandover(expired) }))
    }

    private fun flushOutbox(force: Boolean) {
        expireStaleHeld()
        val waiting = heldMessage()?.takeIf { it.delivery == Delivery.WAITING }
        if (waiting == null || thinkingSince != null) return
        if (!force && !Outbox.isDue(handoverOf(waiting)!!, System.currentTimeMillis())) return scheduleOutbox()
        sendHeld()
    }

    private fun sendHeld() {
        outboxJob?.cancel()
        update(current.copy(messages = withLastMessage { it.withHandover(Outbox.sending(handoverOf(it))) }))
        startTurn()
    }

    fun retryHeld() {
        val held = heldMessage()
        if (thinkingSince != null || held == null) return
        if (held.delivery == Delivery.UNSURE) Outbox.retryWarning(held.time, System.currentTimeMillis())?.let { notice = it }
        sendHeld()
    }

    fun deleteHeld() {
        outboxJob?.cancel()
        update(current.copy(messages = current.messages.filter { it.delivery == null }))
    }

    private fun watchNetwork() {
        val manager = getApplication<Application>().getSystemService(ConnectivityManager::class.java) ?: return
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                viewModelScope.launch(Dispatchers.Main) { flushOutbox(force = true) }
            }

            override fun onLost(network: Network) {
                viewModelScope.launch(Dispatchers.Main) { live.networkLost() }
            }
        }
        try {
            manager.registerDefaultNetworkCallback(callback)
            networkCallback = callback
        } catch (error: SecurityException) {
            Log.w(LOG_TAG, "can't watch the network, so waiting messages retry on a timer only", error)
        }
    }

    fun snooze(choice: SnoozeChoice, customMs: Long? = null) {
        try {
            update(current.copy(snoozedUntil = Snooze.until(choice, System.currentTimeMillis(), ZoneId.systemDefault(), customMs)))
        } catch (refused: SnoozeRefused) {
            notice = refused.message
        }
    }

    fun clearSnooze() {
        update(current.copy(snoozedUntil = null))
    }

    fun snoozeNote(nowMs: Long): String? = current.snoozedUntil?.takeIf { Snooze.isSnoozed(it, nowMs) }
        ?.let { Snooze.label(it, nowMs, ZoneId.systemDefault()) }

    private suspend fun awaitReply(conversationId: String, jobId: String) {
        val wait = AnswerWait(System.currentTimeMillis(), GIVE_UP_MS)
        var isAway = false
        val spokenTurn = SpokenTurn()
        while (!wait.isOver(System.currentTimeMillis())) {
            val asked = System.currentTimeMillis()
            val job = try {
                withContext(Dispatchers.IO) { client.chatJob(jobId) }
            } catch (error: ArtyException) {
                val awayReason = ChatWait.awayReason(error)
                if (awayReason != null) {
                    isAway = true
                    if (current.id == conversationId) {
                        waitCheck.jobSpoke()
                        waitNote = awayReason
                    }
                    delay(SpokenTurn.POLL_MS)
                    wait.wasAway(System.currentTimeMillis() - asked)
                    continue
                }
                val failure = ChatWait.failure(error)
                if (failure != null && Outbox.replyNeverCame(failure)) {
                    holdLastMessage(conversationId, Delivery.UNSURE)
                    return
                }
                if (failure != null) {
                    finishTurn(conversationId, StoredMessage("assistant", failure, System.currentTimeMillis(), failed = true))
                    return
                }
                null // offline for a moment: keep waiting
            }
            if (job != null && isAway) {
                isAway = false
                if (current.id == conversationId) waitNote = null
            }
            if (job != null && !job.finished) {
                if (current.id == conversationId && Ratings.usesArtyBrain(current.model) && job.wait != null) {
                    waitCheck.jobSpoke()
                    waitNote = WaitNote.text(job.wait)
                }
                sayBusyLine(conversationId, spokenTurn, job)
                showPartial(conversationId, job.partial)
                showSteps(conversationId, job.timeline)
                if (current.id == conversationId) thinkingPick = job.report
            }
            if (job != null && job.finished) {
                val reply = if (job.status == "done") {
                    val (text, action) = PhoneAction.split(job.answer.orEmpty())
                    StoredMessage("assistant", text, System.currentTimeMillis(), job.toolsUsed, phoneAction = action?.toJson(), report = job.report?.copy(thinkingAsked = askedThinking),
                        ratedText = job.answer?.takeIf { it != text })
                } else {
                    StoredMessage("assistant", "Arty hit an error: ${job.error}", System.currentTimeMillis(), failed = true)
                }
                finishTurn(conversationId, reply.copy(timeline = ReplySteps.stored(job.timeline)))
                return
            }
            delay(spokenTurn.pollMs(speakNextReply))
        }
        holdLastMessage(conversationId, Delivery.UNSURE)
    }

    private fun finishTurn(conversationId: String, reply: StoredMessage) {
        val conversation = (if (current.id == conversationId) current else store.load(conversationId)) ?: return
        val switched = reply.report?.persistedPick()
        if (switched != null) prefs.edit().putString(PREF_MODEL_CHOICE, switched).apply()
        val asked = conversation.messages.map { if (it.delivery == Delivery.SENDING) it.withHandover(null) else it }
        val updated = conversation.copy(messages = asked + reply, pendingJobId = null, pendingThinking = false, updated = System.currentTimeMillis(),
            model = switched ?: conversation.model)
        if (!reply.failed) ArtyWidget.setLatest(getApplication(), reply.content)
        // Away from the app: "Arty has replied" with its first few words, like other assistants do.
        if (!onScreen && !Snooze.isSnoozed(conversation.snoozedUntil, System.currentTimeMillis())) {
            Announcements.showReply(getApplication(), conversationId, reply.content, reply.failed)
        }
        // Just asked for: open the call or text straight away (it still waits for the user to press call or send).
        if (onScreen) PhoneAction.fromJson(reply.phoneAction)?.takeIf { it.startsWhenTheReplyArrives }?.let(::startOnThePhone)
        if (current.id == conversationId) {
            update(updated)
            live.keepToModel(canWatch)
            thinkingSince = null
            turnChanged()
            thinkingPick = null
            val readOutEarly = spokenEarly
            clearLiveReply()
            if (speakNextReply && (!reply.failed || inCall)) {
                // The answer starts with what was already read out, so only the rest is still to say.
                if (readOutEarly.isNotEmpty() && reply.content.startsWith(readOutEarly)) speakMore(reply.content.removePrefix(readOutEarly))
                else speak(reply.content)
            }
        } else {
            store.save(updated)
            conversations = store.list()
        }
    }

    private fun sayBusyLine(conversationId: String, turn: SpokenTurn, job: ChatJob) {
        if (current.id != conversationId) return
        val line = turn.lineToSay(job, speakNextReply, speaking) ?: return
        busyLine = line.text
        say(Spoken(line.text, isBusyLine = true), TextToSpeech.QUEUE_ADD)
    }

    private fun showPartial(conversationId: String, partial: String?) {
        if (partial.isNullOrBlank() || current.id != conversationId || partial == partialReply) return
        partialReply = partial
        if (speakNextReply && partial.startsWith(spokenEarly) && partial.length > spokenEarly.length) {
            speakMore(partial.removePrefix(spokenEarly))
            spokenEarly = partial
        }
    }

    private fun showSteps(conversationId: String, timeline: Timeline?) {
        if (timeline == null || current.id != conversationId) return
        liveSteps = timeline
        val since = countedFrom ?: thinkingSince ?: return
        countedFrom = ReplySteps.countedFrom(since, SystemClock.elapsedRealtime(), timeline)
    }

    private fun clearLiveReply() {
        partialReply = null
        busyLine = null
        spokenEarly = ""
        liveSteps = null
        countedFrom = null
    }

    private fun watchHeld(change: HeldWatcher.() -> Unit) {
        viewModelScope.launch(heldContext) { heldWatcher.change() }
    }

    private fun turnChanged() {
        val active = thinkingSince != null
        watchHeld { setTurnActive(active) }
        if (!active) waitNote = null
        if (!active) stopWaitCheck()
    }

    private fun stopWaitCheck() {
        waitCheck.cancel()
        waitCheckJob?.cancel()
        waitCheckJob = null
    }

    private fun noteWaitWhileSending() {
        stopWaitCheck()
        if (!Ratings.usesArtyBrain(current.model)) return
        val ticket = waitCheck.begin(current.id)
        waitCheckJob = viewModelScope.launch {
            val note = try {
                WaitNote.text(withContext(Dispatchers.IO) { client.wait() })
            } catch (error: ArtyException) {
                null
            }
            if (thinkingSince != null && waitCheck.shouldApply(ticket, current.id)) waitNote = note
        }
    }

    private fun showQuietly(error: ArtyException, whatFailed: String) {
        val text = Problem.text(error, whatFailed)
        if (quietNotices.allow(text)) notice = text
    }

    fun undo(item: HeldItem) = viewModelScope.launch {
        if (!inFlight.tryStart("undo:${item.id}")) return@launch
        notice = try {
            when (withContext(Dispatchers.IO) { client.undoHeld(item.id) }) {
                UndoOutcome.Stopped -> HeldView.confirmation(item.kind)
                UndoOutcome.TooLate -> "Too late to stop that one: it has already gone through."
                UndoOutcome.Gone -> "Arty isn't holding that any more."
            }
        } catch (error: ArtyException) {
            Problem.text(error, "stop that")
        } finally {
            inFlight.finish("undo:${item.id}")
        }
        watchHeld { refresh() }
    }

    var undoList by mutableStateOf<UndoList?>(null); private set
    var undoStatus by mutableStateOf<String?>(null); private set

    fun refreshUndo() {
        undoStatus = null
        reloadUndo()
    }

    fun reloadUndo() = viewModelScope.launch {
        if (!inFlight.tryStart(UNDO_KEY)) return@launch
        try {
            undoList = withContext(Dispatchers.IO) { client.undoList() }
        } catch (error: ArtyException) {
            undoStatus = UndoPage.problem(error)
        } finally {
            inFlight.finish(UNDO_KEY)
        }
    }

    fun undoEntry(entry: UndoEntry) = viewModelScope.launch {
        if (!inFlight.tryStart("undo:${entry.id}")) return@launch
        undoStatus = try {
            withContext(Dispatchers.IO) { client.undoEntry(entry.id) }
        } catch (error: ArtyException) {
            error.message
        } finally {
            inFlight.finish("undo:${entry.id}")
        }
        reloadUndo()
        watchHeld { refresh() }
    }

    fun canRate(message: StoredMessage): Boolean = Ratings.canRate(
        message.role, message.content, message.failed, message.noRating, current.model, message.report?.model?.ifBlank { null }, models, modelsKnown,
    )

    private fun ratingKey(conversationId: String, message: StoredMessage) = ratingKey(conversationId, message.identity())

    private fun ratingKey(conversationId: String, message: MessageIdentity) = "rate:$conversationId:${message.hashCode()}"

    fun ratingBusy(index: Int): Boolean =
        current.messages.getOrNull(index)?.let { ratingsBusy.contains(ratingKey(current.id, it)) } ?: false

    private var ratingsBusy by mutableStateOf(emptySet<String>())
    val openReason = OpenReason()

    fun reasonAskedFor(index: Int): RatingReason? =
        openReason.under(current.id, current.messages.getOrNull(index)?.identity())

    fun sendReason(asked: RatingReason) {
        val reason = openReason.typed.trim().ifEmpty { return openReason.close() }
        whileRating(asked.conversationId, asked.target) {
            val outcome = withContext(Dispatchers.IO) { client.rate(asked.reply, asked.rating, asked.question, reason) }
            notice = if (outcome == RatingOutcome.Refused) Ratings.REFUSED else Ratings.REASON_KEPT
            openReason.closeAfter(asked)
        }
    }

    private fun whileRating(conversationId: String, target: MessageIdentity, step: suspend () -> Unit) {
        val key = ratingKey(conversationId, target)
        if (!inFlight.tryStart(key)) return
        ratingsBusy = ratingsBusy + key
        viewModelScope.launch {
            try {
                step()
            } catch (error: ArtyException) {
                notice = if (error.accessLapsed) Problem.ACCESS_LAPSED else Problem.text(error, "keep that rating")
            } finally {
                inFlight.finish(key)
                ratingsBusy = ratingsBusy - key
            }
        }
    }

    fun rate(index: Int, value: String) {
        val conversationId = current.id
        val reply = current.messages.getOrNull(index) ?: return
        val asked = current.messages.take(index).lastOrNull { it.role == "user" }?.content
        val target = reply.identity()
        whileRating(conversationId, target) {
            if (openReason.isAbout(target)) openReason.close()
            if (reply.rating == value) {
                reply.ratingId?.let { id -> withContext(Dispatchers.IO) { client.removeRating(id) } }
                patchMessage(conversationId, target) { it.copy(rating = null, ratingId = null) }
                return@whileRating
            }
            val rated = reply.ratedText ?: reply.content
            when (val outcome = withContext(Dispatchers.IO) { client.rate(rated, value, asked) }) {
                RatingOutcome.Refused -> {
                    patchMessage(conversationId, target) { it.copy(rating = null, ratingId = null, noRating = true) }
                    notice = Ratings.REFUSED
                }
                is RatingOutcome.Saved -> {
                    patchMessage(conversationId, target) { it.copy(rating = value, ratingId = outcome.id) }
                    openReason.ask(RatingReason(conversationId, target, rated, asked, value))
                }
            }
        }
    }

    private fun patchMessage(conversationId: String, target: MessageIdentity, change: (StoredMessage) -> StoredMessage) {
        val outcome = MessagePatch.apply(store, current, conversationId, target, change) ?: return
        if (outcome.isCurrent) update(outcome.conversation) else conversations = outcome.conversations
    }

    private fun update(conversation: Conversation) {
        current = conversation.copy(updated = System.currentTimeMillis())
        store.save(current)
        conversations = store.list()
    }

    private fun newChatModel(): String = TurnStatus.newChatModel(prefs.getString(PREF_MODEL_CHOICE, null))

    fun newChat() {
        waitJob?.cancel()
        thinkingSince = null
        turnChanged()
        thinkingPick = null
        clearLiveReply()
        openedSteps.forget()
        current = Conversation(model = newChatModel())
        live.keepTo(ChatIds.plain(current.id))
        prefs.edit().remove(PREF_LAST_CHAT).apply()
    }

    /** Opens a conversation by id (tapping "Arty has replied"); does nothing if it no longer exists. */
    fun openById(conversationId: String) {
        if (current.id == conversationId) return showChat()
        store.load(conversationId)?.let { open(it) }
        showChat()
    }

    fun open(conversation: Conversation) {
        if (!modelsKnown) refreshModels()
        val conversation = awake(MessagePatch.fresh(store, conversation))
        waitJob?.cancel()
        thinkingSince = null
        turnChanged()
        thinkingPick = null
        clearLiveReply()
        openedSteps.forget()
        current = conversation
        live.keepTo(ChatIds.plain(current.id))
        prefs.edit().putString(PREF_LAST_CHAT, conversation.id).apply()
        conversation.pendingJobId?.let { jobId ->
            askedThinking = conversation.pendingThinking
            thinkingSince = SystemClock.elapsedRealtime()
            turnChanged()
            waitJob = viewModelScope.launch { awaitReply(conversation.id, jobId) }
        }
        scheduleOutbox()
    }

    private fun awake(conversation: Conversation): Conversation {
        val interrupted = conversation.messages.lastOrNull()?.takeIf { it.delivery == Delivery.SENDING && conversation.pendingJobId == null }
        val messages = if (interrupted == null) conversation.messages else conversation.messages.dropLast(1) + interrupted.withHandover(Outbox.afterRestart(handoverOf(interrupted)!!))
        val snoozedUntil = Snooze.clearIfPast(conversation.snoozedUntil, System.currentTimeMillis())
        if (messages === conversation.messages && snoozedUntil == conversation.snoozedUntil) return conversation
        return conversation.copy(messages = messages, snoozedUntil = snoozedUntil).also { store.save(it) }
    }

    fun delete(conversation: Conversation) {
        deletePictures(conversation)
        store.delete(conversation.id)
        conversations = store.list()
        if (current.id == conversation.id) newChat()
    }

    fun chooseModel(model: String) {
        prefs.edit().putString(PREF_MODEL_CHOICE, model).apply()
        current = current.copy(model = model)
        if (current.messages.isNotEmpty()) store.save(current)
        live.keepToModel(canWatch)
    }

    fun refreshModels() = viewModelScope.launch {
        try {
            models = withContext(Dispatchers.IO) { client.models() }
            modelsKnown = true
            if (current.messages.isEmpty() && models.isNotEmpty() && models.none { it.id == current.model }) {
                current = current.copy(model = TurnStatus.defaultModel(models))
            }
            live.keepToModel(canWatch)
        } catch (error: ArtyException) {
            notice = error.message
        }
    }

    // ---- voice ----

    fun speak(text: String) = say(Spoken(text), TextToSpeech.QUEUE_FLUSH)

    /** Reads [text] out after whatever is being said now. */
    private fun speakMore(text: String) {
        if (text.isNotBlank()) say(Spoken(text), TextToSpeech.QUEUE_ADD)
    }

    private fun say(spoken: Spoken, queueMode: Int) {
        val utterance = "arty-${++utterances}"
        if (voiceChoice?.isOffered != true) return sayOnThePhone(utterance, spoken, queueMode)
        if (queueMode == TextToSpeech.QUEUE_FLUSH) silence()
        lastUtterance = utterance
        speech.add(utterance, spoken)
        speaking = true
        serverVoice.say(utterance, spoken, speakableText(spoken.text), isNewAnswer || queueMode == TextToSpeech.QUEUE_FLUSH)
        isNewAnswer = false
    }

    private fun sayInstead(utterance: String, spoken: Spoken) {
        val newest = lastUtterance
        sayOnThePhone(utterance, spoken, TextToSpeech.QUEUE_ADD)
        lastUtterance = newest
    }

    private suspend fun soundOf(text: String, answer: String): ByteArray? = untilStopped { onOpen ->
        try {
            client.speech(text, answer, onOpen)
        } catch (error: ArtyException) {
            Log.w(TAG_VOICE, "the server didn't speak, so the phone does: ${error.message}")
            null
        }
    }

    private fun refreshVoiceChoice() = viewModelScope.launch {
        voiceChoice = try {
            withContext(Dispatchers.IO) { client.speakingVoice() }
        } catch (error: ArtyException) {
            Log.i(TAG_VOICE, "the server offers no choice of a voice: ${error.message}")
            null
        }
    }

    fun chooseVoice(voice: String) = viewModelScope.launch {
        notice = try {
            voiceChoice = withContext(Dispatchers.IO) { client.saveSpeakingVoice(voice) }
            VoiceChoice.SAVED
        } catch (error: ArtyException) {
            error.message
        }
    }

    private fun sayOnThePhone(utterance: String, spoken: Spoken, queueMode: Int) {
        if (queueMode == TextToSpeech.QUEUE_FLUSH || !ttsAnswered) speech.startOver()
        if (!ttsAnswered) {
            speech.add(utterance, spoken)
            sayOnceReady = spoken
            speaking = true
            return
        }
        if (!ttsReady) {
            speaking = false
            notice = NO_READ_ALOUD
            return
        }
        lastUtterance = utterance
        speech.add(utterance, spoken)
        speaking = true
        if (tts.speak(speakableText(spoken.text), queueMode, null, utterance) != TextToSpeech.SUCCESS) finishedSpeaking(utterance)
    }

    fun stopSpeaking() {
        val stillToSay = speech.stop() ?: return stopTheAnswer()
        silence()
        stillToSay.forEach { say(it, TextToSpeech.QUEUE_ADD) }
    }

    private fun stopTheAnswer() {
        silence()
        if (thinkingSince != null) speakNextReply = false
    }

    private fun silence() {
        speech.startOver()
        sayOnceReady = null
        serverVoice.stop()
        tts.stop()
        speaking = false
    }

    // TTS reports on its own thread. Speech is queued, so it's over when the last queued part is.
    private fun finishedSpeaking(utterance: String?) {
        viewModelScope.launch(Dispatchers.Main) {
            speech.finished(utterance)
            if (utterance == lastUtterance) speaking = false
        }
    }

    // ---- voice calls ----

    private var callReports: Job? = null

    fun startCall() {
        live.keepTo(null)
        inCall = true
        CheckInCalls.beginArtyCall(getApplication())
        callReports?.cancel()
        callReports = viewModelScope.launch(Dispatchers.IO) {
            while (true) {
                CheckInCalls.report(getApplication(), client)
                delay(CheckIns.IN_CALL_REPORT_MS)
            }
        }
    }

    fun endCall() {
        inCall = false
        CheckInCalls.endArtyCall()
        callReports?.cancel()
        reportRinging()
        speakNextReply = autoSpeak // a reply still on its way shouldn't be read out after hanging up
        stopTheAnswer()
    }

    fun toggleAutoSpeak() {
        autoSpeak = !autoSpeak
        prefs.edit().putBoolean(PREF_AUTO_SPEAK, autoSpeak).apply()
    }

    val canWatch: Boolean get() = models.firstOrNull { it.id == current.model }?.canWatch != false

    val thinkingAvailable: Boolean get() = ReplyMode.thinkingAvailable(models, current.model)

    fun chooseReplyMode(mode: ReplyMode) {
        if (!thinkingAvailable) return
        replyMode = mode
        prefs.edit().putString(PREF_REPLY_MODE, mode.stored).apply()
    }

    fun toggleConfidence() {
        confidenceOn = !confidenceOn
        prefs.edit().putBoolean(PREF_CONFIDENCE_ON, confidenceOn).apply()
    }

    fun nextConfidencePercent() {
        confidencePercent = ConfidenceSetting.nextPercent(confidencePercent)
        prefs.edit().putInt(PREF_CONFIDENCE_PERCENT, confidencePercent).apply()
    }

    var checkIns by mutableStateOf<List<CheckIn>?>(null); private set
    var checkInProblem by mutableStateOf<String?>(null); private set
    var checkInsRequests by mutableStateOf(0); private set
    var ringAllowed by mutableStateOf(CheckInCalls.isAllowed(application)); private set
    var ringNote by mutableStateOf<String?>(null); private set

    fun showCheckIns() {
        checkInsRequests++
        refreshCheckIns()
    }

    fun refreshCheckIns() = load {
        checkInProblem = try {
            checkIns = withContext(Dispatchers.IO) { client.checkIns() }
            null
        } catch (error: ArtyException) {
            CheckIns.listProblem(error)
        }
    }

    fun refreshRingNote() {
        val application = getApplication<Application>()
        ringNote = CheckIns.ringNote(ringAllowed, CheckInCalls.isBlocked(application), LiveConnection.enabled(application))
    }

    fun allowRing(on: Boolean) {
        ringAllowed = on
        CheckInCalls.setAllowed(getApplication(), on)
        refreshRingNote()
        reportRinging()
    }

    private fun reportRinging() = viewModelScope.launch(Dispatchers.IO) { CheckInCalls.report(getApplication(), client) }

    fun stepCheckIn(id: Long, step: String, due: Double? = null) = changeCheckIn(id) { client.stepCheckIn(id, step, due) }

    fun deleteCheckIn(checkIn: CheckIn) = changeCheckIn(checkIn.id) { client.deleteCheckIn(checkIn.id) }

    private fun changeCheckIn(id: Long, change: () -> Unit) = load {
        withContext(Dispatchers.IO) { change() }
        CheckInCalls.clear(getApplication(), id)
        refreshCheckIns()
    }

    fun startCheckIn(id: Long, due: Double, byCall: Boolean) {
        if (inCall || !inFlight.tryStart("check-in:$id")) return
        load {
            try {
                val started = withContext(Dispatchers.IO) { client.startCheckIn(id, due, byCall) }
                CheckInCalls.clear(getApplication(), id)
                openCheckInChat(started, byCall)
            } finally {
                inFlight.finish("check-in:$id")
            }
        }
    }

    private fun openCheckInChat(started: CheckInStart, byCall: Boolean) {
        newChat()
        val opening = StoredMessage("assistant", started.opening, System.currentTimeMillis(), noRating = true)
        update(Conversation(id = started.chatId, title = CHECK_IN_CHAT_TITLE, model = newChatModel(), messages = listOf(opening)))
        prefs.edit().putString(PREF_LAST_CHAT, started.chatId).apply()
        showChat()
        if (!byCall) return
        startCall()
        speak(started.opening)
    }

    // ---- tasks, schedules, memory ----

    private fun load(block: suspend () -> Unit) = viewModelScope.launch {
        loading = true
        try {
            block()
        } catch (error: ArtyException) {
            notice = error.message
        } finally {
            loading = false
        }
    }

    fun refreshTasks() = load { tasks = withContext(Dispatchers.IO) { client.tasks() } }

    /** Everything Arty has sent (the Updates tab), newest first. */
    var updates by mutableStateOf<List<Announcement>>(emptyList()); private set
    var updatesRequests by mutableStateOf(0); private set
    private var lastSeenUpdate by mutableStateOf(prefs.getLong(PREF_LAST_SEEN_UPDATE, -1L))
    val unseenUpdates: Int get() = updates.count { it.id > lastSeenUpdate }

    init {
        // New announcements (from the live feed or the background check) go straight into the list.
        Announcements.onFresh = { fresh ->
            viewModelScope.launch(Dispatchers.Main) {
                updates = (fresh.reversed() + updates).distinctBy { it.id }.take(MAX_UPDATES)
                if (live.isOn) notice = LiveCameraWords.inUpdates(fresh.last().title)
            }
        }
        viewModelScope.launch {
            try {
                loadUpdates()
            } catch (error: ArtyException) {
                // The badge waits for the next refresh; the Updates tab says so if it still fails.
            }
        }
    }

    private suspend fun loadUpdates() {
        updates = withContext(Dispatchers.IO) { client.announcements(0).announcements }.reversed()
        if (lastSeenUpdate < 0) markUpdatesSeen() // first run: what came before isn't news
    }

    fun refreshUpdates() = load { loadUpdates() }

    fun showUpdates() {
        updatesRequests++
        refreshUpdates()
    }

    fun markUpdatesSeen() {
        val newest = updates.maxOfOrNull { it.id } ?: return
        if (newest <= lastSeenUpdate) return
        lastSeenUpdate = newest
        prefs.edit().putLong(PREF_LAST_SEEN_UPDATE, newest).apply()
    }

    /** Approve, Deny, Done or Cancel from an update about a paused task. */
    fun decideUpdate(update: Announcement, action: String) = load {
        val taskId = update.taskId ?: return@load
        notice = withContext(Dispatchers.IO) { client.decideTask(taskId, action, card = update.card) }
        tasks = withContext(Dispatchers.IO) { client.tasks() }
    }

    fun decide(task: ArtyTask, action: String) = load {
        notice = withContext(Dispatchers.IO) { client.decideTask(task.id, action, card = task.waitingCard) }
        tasks = withContext(Dispatchers.IO) { client.tasks() }
    }

    fun createTask(instructions: String) = load {
        val task = withContext(Dispatchers.IO) { client.createTask(instructions) }
        notice = "Started task #${task.id}. It'll show up in Updates when it's done."
        tasks = withContext(Dispatchers.IO) { client.tasks() }
    }

    fun refreshSchedules() = load { schedules = withContext(Dispatchers.IO) { client.schedules() } }

    fun createSchedule(instructions: String, whenText: String) = load {
        notice = withContext(Dispatchers.IO) { client.createSchedule(instructions, whenText) }
        schedules = withContext(Dispatchers.IO) { client.schedules() }
    }

    fun cancelSchedule(schedule: Schedule) = load {
        withContext(Dispatchers.IO) { client.cancelSchedule(schedule.id) }
        schedules = withContext(Dispatchers.IO) { client.schedules() }
    }

    // ---- lectures ----

    fun refreshLectures() = load {
        LectureRecorder.saved = LectureRecorder.recordings(getApplication())
        lectures = withContext(Dispatchers.IO) { client.lectures() }
    }

    fun openLecture(lecture: Lecture) = load { openedLecture = withContext(Dispatchers.IO) { client.lecture(lecture.id) } }

    fun closeLecture() {
        openedLecture = null
    }

    /** "Quiz me" on a finished lecture: its revision cards are filed under its title. */
    fun quizOnLecture(lecture: Lecture) {
        openedLecture = null
        showChat()
        send("Quiz me on ${lecture.title.lowercase()}")
    }

    /** Sends a recording made in the app; it's deleted from the phone once Arty has it. */
    fun sendRecording(file: File, title: String) = sendLecture(title, afterwards = { file.delete() }) {
        file.inputStream().use { client.upload(file.name, "audio/mp4", file.length(), it) }
    }

    fun deleteRecording(file: File) {
        file.delete()
        LectureRecorder.saved = LectureRecorder.recordings(getApplication())
    }

    /** Sends an audio or video file from another app (a voice recorder, say). */
    fun sendLectureFile(uri: Uri, title: String) {
        val resolver = getApplication<Application>().contentResolver
        var name = uri.lastPathSegment ?: "recording"
        var size = -1L
        val mime = try {
            resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    cursor.getString(0)?.let { name = it }
                    if (!cursor.isNull(1)) size = cursor.getLong(1)
                }
            }
            resolver.getType(uri) ?: "application/octet-stream"
        } catch (error: SecurityException) {
            notice = "Arty wasn't allowed to read that file."
            return
        }
        if (!mime.startsWith("audio/") && !mime.startsWith("video/")) {
            notice = "That isn't a recording: pick an audio or video file."
            return
        }
        sendLecture(title) { upload(uri, name, mime, size) }
    }

    private fun sendLecture(title: String, afterwards: () -> Unit = {}, upload: () -> Attachment) = viewModelScope.launch {
        sendingLecture = true
        try {
            val lecture = withContext(Dispatchers.IO) { client.startLecture(upload().fileId, title) }
            afterwards()
            lectures = listOf(lecture) + lectures
            notice = "Sent. Arty will tell you when the notes are ready (it takes about half as long as the recording)."
        } catch (error: ArtyException) {
            notice = error.message
        } catch (error: java.io.IOException) {
            notice = "Couldn't read the recording."
        } finally {
            sendingLecture = false
            LectureRecorder.saved = LectureRecorder.recordings(getApplication())
        }
    }

    fun refreshCalendar() = load { calendar = withContext(Dispatchers.IO) { client.calendar(CALENDAR_DAYS) } }

    fun addEvent(title: String, whenText: String) = load {
        notice = withContext(Dispatchers.IO) { client.addEvent(title, whenText) }
        calendar = withContext(Dispatchers.IO) { client.calendar(CALENDAR_DAYS) }
    }

    fun deleteEvent(event: CalendarEvent) = load {
        val id = event.id ?: return@load
        withContext(Dispatchers.IO) { client.deleteEvent(id) }
        notice = "Removed ${event.title}."
        calendar = withContext(Dispatchers.IO) { client.calendar(CALENDAR_DAYS) }
    }

    fun refreshMemory() = load {
        memory = withContext(Dispatchers.IO) { client.memory() }
        loadMemoryOrigins()
    }

    private fun changeMemory(done: String, change: () -> String?) = load {
        try {
            val warning = withContext(Dispatchers.IO) { change() }
            notice = MemoryWarning.shown(done, warning)
        } finally {
            reloadMemory()
            reloadLearned()
        }
    }

    private suspend fun reloadMemory() {
        try {
            memory = withContext(Dispatchers.IO) { client.memory() }
        } catch (error: ArtyException) {
            showQuietly(error, "load what it remembers")
        }
        loadMemoryOrigins()
    }

    private suspend fun loadMemoryOrigins() {
        memoryOrigins = try {
            withContext(Dispatchers.IO) { client.memoryOrigins() }
        } catch (error: ArtyException) {
            MemoryOrigins()
        }
    }

    private suspend fun reloadLearned() = changeLearned { learnedFeed.reload() }

    private suspend fun changeLearned(step: () -> ArtyException?) {
        val error = withContext(Dispatchers.IO) { step() }
        learned = learnedFeed.facts
        learnedNext = learnedFeed.next
        learnedFailed = learnedFeed.failed
        if (error != null) showQuietly(error, "load what it learned") else quietNotices.reset()
    }

    fun refreshLearned() = load { reloadLearned() }

    fun moreLearned() = load { changeLearned { learnedFeed.more() } }

    fun forgetRecent(minutes: Int) = load {
        try {
            val result = withContext(Dispatchers.IO) { client.forgetRecent(minutes) }
            notice = MemoryWarning.shown(ForgetWindow.summary(result.removed, result.entitiesRemoved, minutes), result.warning)
        } catch (error: ArtyException) {
            notice = Problem.text(error, "forget that")
        } finally {
            reloadMemory()
            reloadLearned()
        }
    }

    fun refreshLater() {
        if (!inFlight.tryStart(LATER_KEY)) return
        load {
            try {
                loadLater()
                quietNotices.reset()
            } catch (error: ArtyException) {
                showQuietly(error, "load the answer later list")
            } finally {
                inFlight.finish(LATER_KEY)
            }
        }
    }

    private suspend fun loadLater() {
        val page = withContext(Dispatchers.IO) { client.later() }
        later = page.items
        laterJobs = page.jobs
    }

    fun answerNext(item: LaterItem) = changeLater("front:${item.id}", "move that to the front") {
        client.answerNext(item.id)
        "Moved to the front"
    }

    fun cancelJob(job: LaterJob) = changeLater("cancel-job:${job.id}", "cancel that") {
        client.decideTask(job.id, "cancel")
        "Cancelled."
    }

    private fun changeLater(key: String, whatFailed: String, change: () -> String) {
        if (!inFlight.tryStart(key)) return
        load {
            try {
                notice = withContext(Dispatchers.IO) { change() }
            } catch (error: ArtyException) {
                notice = Problem.text(error, whatFailed)
            } finally {
                inFlight.finish(key)
            }
            reloadLater()
        }
    }

    private suspend fun reloadLater() {
        try {
            loadLater()
        } catch (error: ArtyException) {
            showQuietly(error, "load the answer later list")
        }
    }

    fun cancelLater(item: LaterItem) {
        if (!inFlight.tryStart("cancel:${item.id}")) return
        load {
            try {
                val cancelled = withContext(Dispatchers.IO) { client.cancelLater(item.id) }
                notice = if (cancelled) "Cancelled." else "Too late: Arty is already answering it."
            } catch (error: ArtyException) {
                notice = if (error.status == NOT_FOUND) "That's already gone." else Problem.text(error, "cancel that")
            } finally {
                inFlight.finish("cancel:${item.id}")
            }
            reloadLater()
        }
    }

    fun refreshShares() {
        load { reloadShares() }
    }

    private suspend fun reloadShares() {
        try {
            shares = withContext(Dispatchers.IO) { client.shares() }
        } catch (error: ArtyException) {
            showQuietly(error, "load the share links")
        }
    }

    fun share(kind: String, sourceId: String, hours: Int) {
        val key = ShareView.key(kind, sourceId)
        if (!inFlight.tryStart("share:$key")) return
        load {
            try {
                val made = withContext(Dispatchers.IO) { client.createShare(kind, sourceId, hours) }
                madeShares = madeShares + (key to made)
            } catch (error: ArtyException) {
                notice = ShareView.failureWords(error.status) ?: Problem.text(error, "make the share link")
            } finally {
                inFlight.finish("share:$key")
            }
            reloadShares()
        }
    }

    fun revokeShare(id: String) {
        if (!inFlight.tryStart("revoke-share:$id")) return
        load {
            try {
                withContext(Dispatchers.IO) { client.revokeShare(id) }
                madeShares = madeShares.filterValues { it.id != id }
                notice = "Link revoked."
            } catch (error: ArtyException) {
                notice = if (error.status == NOT_FOUND) "That link is already gone." else Problem.text(error, "revoke the link")
            } finally {
                inFlight.finish("revoke-share:$id")
            }
            reloadShares()
        }
    }

    fun addMemory(entity: String, fact: String) = changeMemory("Remembered.") {
        client.addMemory(entity.trim(), fact.trim())
        null
    }

    fun editMemory(entity: MemoryEntity, old: String, fact: String) =
        changeMemory("Saved.") { client.editMemory(entity.name, old, fact.trim()) }

    fun deleteMemory(entity: MemoryEntity, fact: String? = null) =
        changeMemory(if (fact == null) "Forgot everything about ${entity.name}." else "Forgotten.") { client.deleteMemory(entity.name, fact) }

    var memoryText by mutableStateOf<MemoryTextDoc?>(null); private set
    var memoryTextUnsaved by mutableStateOf<String?>(null); private set
    var memoryTextStatus by mutableStateOf<String?>(null); private set
    var memoryVersions by mutableStateOf<List<MemoryVersion>>(emptyList()); private set
    var shownMemoryVersion by mutableStateOf<Pair<MemoryVersion, String>?>(null); private set
    var memoryTextConfirm by mutableStateOf<MemoryTextSave.ConfirmLargeDelete?>(null); private set
    private var memoryTextCounted = ""

    fun openMemoryText() = load {
        closeMemoryText()
        memoryText = withContext(Dispatchers.IO) { client.memoryText() }
    }

    fun closeMemoryText() {
        memoryText = null
        memoryTextUnsaved = null
        memoryTextStatus = null
        memoryVersions = emptyList()
        shownMemoryVersion = null
        memoryTextConfirm = null
    }

    fun saveMemoryText(text: String, confirmed: Boolean = false) = load {
        val version = memoryText?.version ?: return@load
        memoryTextConfirm = null
        showMemoryTextSave(withContext(Dispatchers.IO) { client.saveMemoryText(text, version, confirmed) }, text)
    }

    fun removeMemoryFacts(current: String) {
        val next = MemoryText.confirmedSave(memoryTextCounted, current)
        saveMemoryText(next.text, next.confirmed)
    }

    fun keepMemoryText() {
        memoryTextConfirm = null
        memoryTextStatus = "Nothing was saved."
    }

    fun loadMemoryVersions() = load { memoryVersions = withContext(Dispatchers.IO) { client.memoryVersions() } }

    fun showMemoryVersion(version: MemoryVersion) = load {
        shownMemoryVersion = version to withContext(Dispatchers.IO) { client.memoryVersionText(version.id) }
    }

    fun rollbackMemory(version: MemoryVersion, edited: String) = load {
        val result = withContext(Dispatchers.IO) { client.rollbackMemory(version.id, memoryText?.version) }
        showMemoryTextSave(result, edited)
        if (result is MemoryTextSave.Saved) {
            memoryVersions = emptyList()
            shownMemoryVersion = null
        }
    }

    private suspend fun showMemoryTextSave(result: MemoryTextSave, edited: String) {
        memoryTextStatus = MemoryText.outcome(result)
        when (result) {
            is MemoryTextSave.Saved -> {
                memoryText = result.doc
                memoryTextUnsaved = null
                reloadMemory()
                reloadLearned()
            }
            is MemoryTextSave.Stale -> {
                memoryTextUnsaved = edited
                memoryText = result.latest
            }
            is MemoryTextSave.Refused -> Unit
            is MemoryTextSave.ConfirmLargeDelete -> {
                memoryTextCounted = edited
                memoryTextConfirm = result
            }
        }
    }

    var updateCheck by mutableStateOf(prefs.getBoolean(PREF_UPDATE_CHECK, true)); private set
    var appUpdate by mutableStateOf<AppUpdateNotice?>(null); private set
    private var latestVersion: String? = null
    val updateSource = AppUpdate.sourceFor(BuildConfig.ARTY_BASE_URL)

    init {
        viewModelScope.launch { snapshotFlow { speaking || inCall }.collect { HeyArty.setTalking(TALKING_IN_THE_CHAT, it) } }
        viewModelScope.launch(Dispatchers.IO) {
            delay(AppUpdate.FIRST_CHECK_DELAY_MS)
            while (isActive) {
                checkForUpdate()
                delay(AppUpdate.CHECK_EVERY_MS)
            }
        }
    }

    private suspend fun checkForUpdate() {
        if (!updateCheck) return
        try {
            latestVersion = AppUpdate.fetchLatest(BuildConfig.VERSION_NAME, updateSource)
        } catch (error: Exception) {
            Log.i(LOG_TAG, AppUpdate.skippedLine(error))
            return
        } catch (error: StackOverflowError) {
            Log.i(LOG_TAG, AppUpdate.skippedLine(error))
            return
        }
        withContext(Dispatchers.Main) { showAppUpdate() }
    }

    private fun showAppUpdate() {
        appUpdate = AppUpdate.noticeFor(latestVersion, BuildConfig.VERSION_NAME, prefs.getString(PREF_DISMISSED_UPDATE, null), updateCheck)
    }

    fun toggleUpdateCheck() {
        updateCheck = !updateCheck
        prefs.edit().putBoolean(PREF_UPDATE_CHECK, updateCheck).apply()
        showAppUpdate()
    }

    fun dismissAppUpdate() {
        val shown = appUpdate ?: return
        prefs.edit().putString(PREF_DISMISSED_UPDATE, shown.version).apply()
        showAppUpdate()
    }

    override fun onCleared() {
        screenReadings.forget()
        HeyArty.setTalking(TALKING_IN_THE_CHAT, false)
        live.close()
        networkCallback?.let { getApplication<Application>().getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(it) }
        Announcements.onFresh = null
        CheckInCalls.endArtyCall()
        tts.shutdown()
    }
}
