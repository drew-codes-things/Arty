package app.arty.core

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URI
import java.net.URLDecoder
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * Blocking client for Arty's brain API (see docs/API.md in the Arty project).
 * Call it off the main thread. Chat turns use the job endpoints, because Cloudflare
 * cuts off any single request that waits more than 100 seconds.
 */
class ArtyClient(
    private val config: ArtyConfig,
    private val connectTimeoutMs: Int = 15_000,
    private val readTimeoutMs: Int = 45_000,
    private val uploadTimeoutMs: Int = 300_000,
    private val quickTimeoutMs: Int = QUICK_TIMEOUT_MS,
    private val clockMs: () -> Long = { System.nanoTime() / NANOS_PER_MILLI },
    private val networkNow: () -> Any? = { null },
) : PcCalls, LiveCameraBrain {
    private class BrainProof(val atMs: Long, val network: Any?)

    @Volatile
    private var brainProof: BrainProof? = null

    fun models(): List<ModelOption> {
        val reply = request("GET", "/v1/models?remote=1")
        val listed = listOfNotNull(reply.optJSONObject("auto")) + reply.getJSONArray("data").objects()
        return listed.map {
            ModelOption(
                it.getString("id"), it.optString("name", it.getString("id")), it.optString("model"), it.optString("description"),
                it.optBoolean("available", true), it.optString("label"), it.optBoolean("private"),
                if (it.has("can_think") && !it.isNull("can_think")) it.optBoolean("can_think") else null,
                it.optStringOrNull("tier_words").orEmpty(), it.optStringOrNull("tier_label").orEmpty(),
                it.optBoolean("can_watch", true),
            )
        }
    }

    fun speakingVoice(): VoiceChoice = VoiceChoice.fromJson(request("GET", SPEAKING_VOICE_PATH))

    fun saveSpeakingVoice(voice: String): VoiceChoice = VoiceChoice.fromJson(request("PUT", SPEAKING_VOICE_PATH, JSONObject().put("voice", voice)))

    fun speech(text: String, answer: String, onOpen: (close: () -> Unit) -> Unit = { }): ByteArray {
        val sound = ByteArrayOutputStream()
        val bytes = JSONObject().put("text", text).put("answer", answer).toString().toByteArray()
        val prepare = { connection: HttpURLConnection ->
            onOpen(connection::disconnect)
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
        }
        exchange("POST", SPEECH_PATH, SPEECH_TIMEOUT_MS, into = sound, prepare = prepare) { connection ->
            connection.outputStream.use { it.write(bytes) }
        }
        return sound.toByteArray()
    }

    /** Starts a chat turn and returns its job id; poll it with [chatJob]. */
    fun startChat(messages: List<ChatMessage>, model: String, chatId: String? = null, replyMode: ReplyMode? = null,
                  confidence: Int? = null, turnId: String? = null, workApps: List<String>? = null, liveCamera: String? = null,
                  heardIn: LiveSending? = null, isSpoken: Boolean = false): String {
        val history = JSONArray()
        messages.forEach { history.put(it.toJson()) }
        // "client": the brain then knows this app can open calls and texts for the user.
        val body = JSONObject().put("model", model).put("messages", history).put("client", "phone")
            .put("features", JSONArray(listOf("device_actions", "camera", "pictures") + listOfNotNull(SCREEN_FEATURE.takeIf { workApps != null }))).put("arty_named_model", true).put(STEPS_FIELD, true)
        chatId?.let { body.put("chat_id", it) }
        replyMode?.let { body.put(THINKING_FIELD, it.thinks) }
        confidence?.let { body.put(CONFIDENCE_FIELD, it) }
        turnId?.let { body.put(TURN_ID_FIELD, it) }
        workApps?.let { body.put(WORK_APPS_FIELD, JSONArray(it)) }
        if (isSpoken) SPOKEN_FIELDS.forEach { body.put(it, true) }
        liveCamera?.let { body.put(LIVE_CAMERA_FIELD, it) }
        val beforeSending = heardIn?.let { sending -> { _: HttpURLConnection -> sending.requireOn() } }
        return exchangeJson("POST", "/v1/chat/jobs", readTimeoutMs, body, beforeSending = beforeSending).getString("id")
    }

    /** Uploads one file for use in chat (POST /v1/files). [size] must be exact; the brain refuses over [MAX_UPLOAD_BYTES]. */
    fun upload(name: String, mime: String, size: Long, content: InputStream): Attachment {
        if (size > MAX_UPLOAD_BYTES) throw ArtyException(413, "That file is too big: Arty takes up to ${MAX_UPLOAD_BYTES / (1024 * 1024)} MB.")
        val prepare = { connection: HttpURLConnection ->
            connection.doOutput = true
            connection.setFixedLengthStreamingMode(size)
            connection.setRequestProperty("Content-Type", mime.ifBlank { "application/octet-stream" })
            connection.setRequestProperty("X-Filename", encodedFileName(name))
        }
        val reply = exchange("POST", "/v1/files", uploadTimeoutMs, prepare = prepare) { connection -> connection.outputStream.use { content.copyTo(it) } }
        val json = JSONObject(reply.decodeToString())
        return Attachment(json.getString("id"), json.optString("name", name), json.optString("mime", mime), json.optString("kind", "other"), json.optLong("size", size))
    }

    /**
     * Downloads a file Arty made. [link] is the link from its reply; only the /arty-files/ part is used,
     * so a link meant for the home network also works through Cloudflare.
     */
    fun download(link: String, target: OutputStream) {
        val path = ARTY_FILE_PATH.find(link.substringBefore('?').substringBefore('#'))?.value
            ?: throw ArtyException(-1, "That isn't a file from Arty.")
        exchange("GET", withEncodedName(path), uploadTimeoutMs, into = target) { }
    }

    fun speakerModel(target: VoiceModelDownload) {
        val mark = "\"${target.sha256}\""
        val prepare = { asking: HttpURLConnection ->
            asking.setRequestProperty("Accept-Encoding", "identity")
            if (target.kept > 0) {
                asking.setRequestProperty("Range", "bytes=${target.kept}-")
                asking.setRequestProperty("If-Range", mark)
            }
        }
        try {
            exchange("GET", SPEAKER_MODEL_PATH, readTimeoutMs, into = target, prepare = prepare, onAnswer = { answer ->
                val kept = if (answer.responseCode == HttpURLConnection.HTTP_PARTIAL) target.kept else 0
                val isTheModel = answer.getHeaderField("ETag")?.removePrefix("W/") == mark && answer.contentLengthLong == target.size - kept
                if (!isTheModel) throw ArtyException(-1, OwnVoiceWords.ANOTHER_MODEL_THERE)
                if (kept == 0L) target.startOver()
            }) { }
        } catch (error: ArtyException) {
            if (error.status != HttpURLConnection.HTTP_NOT_FOUND) throw error
            throw ArtyException(error.status, if (SPEAKER_MODEL_SETTING in error.body) OwnVoiceWords.NONE_THERE else OwnVoiceWords.OLDER_ARTY)
        }
    }

    override fun liveCamera(): LiveCameraOffer {
        brainProof = null
        return exchangeJson("GET", LIVE_CAMERA_PATH, LIVE_CAMERA_TIMEOUT_MS).let {
            LiveCameraOffer(it.optBoolean("enabled"), it.optInt("minutes"), it.optBoolean("can_look"), it.optBoolean("goes_online"))
        }
    }

    override fun startLiveCamera(chat: String, sending: LiveSending): LiveCameraStart {
        brainProof = null
        val begun = liveCameraStep("", JSONObject().put("agreed", true), chat) { sending.requireOn() }
        val session = begun.optStringOrNull("session").orEmpty()
        if (session.isEmpty()) throw ArtyException(-1, NOT_UNDERSTOOD)
        return LiveCameraStart(session, begun.secondsLeft())
    }

    override fun showLiveCamera(session: String, chat: String, jpeg: ByteArray, sending: LiveSending): LiveCameraAnswer =
        liveCameraStep("/frame", JSONObject().put("session", session).put("picture", Base64.getEncoder().encodeToString(jpeg)), chat) { sending.begin(it::disconnect) }.toLiveCameraAnswer()

    override fun keepLiveCamera(session: String, chat: String, sending: LiveSending): LiveCameraAnswer =
        liveCameraStep("/alive", JSONObject().put("session", session), chat) { sending.begin(it::disconnect) }.toLiveCameraAnswer()

    override fun stopLiveCamera(session: String, chat: String) {
        liveCameraStep("/stop", JSONObject().put("session", session), chat)
    }

    private fun liveCameraStep(step: String, body: JSONObject, chat: String, beforeSending: (HttpURLConnection) -> Unit = {}): JSONObject =
        exchangeJson("POST", LIVE_CAMERA_PATH + step, LIVE_CAMERA_TIMEOUT_MS, body.put("chat_id", chat).put("via", TaskNotifications.ANSWERED_VIA), beforeSending = beforeSending)

    private fun JSONObject.toLiveCameraAnswer() = LiveCameraAnswer(secondsLeft(), optStringOrNull("said"), optBoolean("taken"), optBoolean("send_again"))

    private fun JSONObject.secondsLeft(): Int = (opt("seconds_left") as? Number)?.toInt() ?: throw ArtyException(-1, NOT_UNDERSTOOD)

    fun pictureStatus(): String = request("GET", "/v1/pictures/status").optString("reason").ifBlank { DrawnPicture.STATUS_UNKNOWN }

    fun picture(id: String): DrawnPicture = DrawnPicture.fromJson(request("GET", "/v1/pictures/${encode(id)}"))

    fun pictureImage(id: String, target: OutputStream) {
        exchange("GET", "/v1/pictures/${encode(id)}/image", uploadTimeoutMs, into = target) { }
    }

    fun stopPicture(id: String) {
        request("POST", "/v1/pictures/${encode(id)}/stop", JSONObject())
    }

    fun deletePicture(id: String) {
        request("DELETE", "/v1/pictures/${encode(id)}")
    }

    private fun withEncodedName(path: String): String =
        path.substringBeforeLast('/') + "/" + URLEncoder.encode(plainName(path.substringAfterLast('/')), "UTF-8").replace("+", "%20")

    fun chatJob(id: String): ChatJob {
        val job = request("GET", "/v1/chat/jobs/${encode(id)}")
        val arty = job.optJSONObject("arty")
        val timeline = ReplySteps.read(arty?.remove(TIMELINE_KEY) as? JSONObject)
        return ChatJob(
            id = id,
            status = job.getString("status"),
            answer = job.optStringOrNull("answer"),
            toolsUsed = job.optJSONArray("tools_used")?.strings().orEmpty(),
            error = job.optStringOrNull("error"),
            partial = job.optStringOrNull("partial"),
            report = TurnReport.fromJson(arty?.takeIf { it.length() > 0 }),
            wait = job.optJSONObject("wait")?.toWaitInfo(),
            timeline = timeline,
            busyLine = job.optJSONObject("busy_line")?.let { BusyLine(it.optLong("id"), it.optString("text")) }?.takeIf { it.text.isNotBlank() },
        )
    }

    fun stepSentences(turn: TurnAddress): Map<Long, String> = StepDetails.readSentences(stepsOf(turn, ""))

    fun stepDetails(turn: TurnAddress, stepId: Long): StepOpened = try {
        StepDetails.read(stepsOf(turn, "/$stepId"))
    } catch (error: ArtyException) {
        if (error.status != HTTP_NOT_FOUND) throw error
        StepOpened.NotKept
    }

    private fun stepsOf(turn: TurnAddress, which: String): JSONObject =
        exchangeJson("GET", "/v1/chat/turns/${encode(turn.turnId)}/steps$which", readTimeoutMs, headers = mapOf(CHAT_HEADER to turn.chatId))

    /**
     * What Arty has announced since [after]. With [waitSeconds] (at most 55, under Cloudflare's limit)
     * the brain holds the request until something arrives. after = 0, wait = 0 learns where "now" is.
     */
    fun announcements(after: Long, waitSeconds: Int = 0): AnnouncementFeed {
        val json = exchangeJson("GET", "/v1/announcements?after=$after&wait=$waitSeconds", (waitSeconds + 15) * 1000)
        val items = json.optJSONArray("announcements")?.objects().orEmpty().map {
            val kind = it.optString("kind", "message")
            Announcement(
                id = it.getLong("id"),
                kind = kind,
                title = it.optString("title"),
                message = it.optString("message"),
                taskId = if (it.isNull("task_id")) null else it.optLong("task_id"),
                actions = it.optJSONArray("actions")?.strings().orEmpty(),
                created = it.optDouble("created", 0.0),
                category = NotificationCategory.fromWire(if (it.isNull("category")) null else it.optString("category"), kind),
                card = it.optStringOrNull("card"),
                checkIn = if (it.isNull("check_in")) null else it.optLong("check_in"),
            )
        }
        return AnnouncementFeed(items, json.optLong("last", after))
    }

    /** Arty's own and Google's events for the next [days] days, soonest first. Times are ISO 8601 with offset. */
    fun calendar(days: Int = 30): List<CalendarEvent> =
        request("GET", "/v1/calendar?days=$days").optJSONArray("events")?.objects().orEmpty().map {
            CalendarEvent(
                id = if (it.has("id") && !it.isNull("id")) it.getLong("id") else null,
                title = it.optString("title"),
                start = it.optString("start"),
                end = it.optString("end"),
                allDay = it.optBoolean("all_day"),
                location = it.optString("location"),
                repeats = it.optBoolean("repeats"),
                calendar = it.optString("calendar", "Arty"),
            )
        }

    /** Adds an event from plain words ("Tuesday 3pm", "every Monday 6pm"); returns Arty's confirmation. */
    fun addEvent(title: String, whenText: String, durationMinutes: Int? = null, location: String = ""): String {
        val body = JSONObject().put("title", title).put("when", whenText).put("location", location)
        durationMinutes?.let { body.put("duration_minutes", it) }
        return request("POST", "/v1/calendar", body).optString("message")
    }

    fun deleteEvent(id: Long) {
        request("DELETE", "/v1/calendar/$id")
    }

    /** Hands an uploaded recording ([upload]) to Arty to turn into notes and revision cards. */
    fun startLecture(fileId: String, title: String): Lecture =
        request("POST", "/v1/lectures", JSONObject().put("file_id", fileId).put("title", title)).toLecture()

    fun lectures(): List<Lecture> = request("GET", "/v1/lectures").getJSONArray("lectures").objects().map { it.toLecture() }

    fun lecture(id: Long): Lecture = request("GET", "/v1/lectures/$id").toLecture()

    private fun JSONObject.toLecture() = Lecture(
        id = getLong("id"),
        title = optString("title"),
        status = optString("status"),
        durationSeconds = if (has("duration") && !isNull("duration")) getDouble("duration") else null,
        cards = optInt("cards"),
        error = optStringOrNull("error"),
        created = optDouble("created", 0.0),
        notes = optStringOrNull("notes"),
        transcript = optStringOrNull("transcript"),
    )

    fun tasks(limit: Int = 50): List<ArtyTask> =
        request("GET", "/v1/tasks?limit=$limit").getJSONArray("tasks").objects().map { it.toTask() }

    fun createTask(instructions: String, title: String = ""): ArtyTask =
        request("POST", "/v1/tasks", JSONObject().put("instructions", instructions).put("title", title)).toTask()

    /** Answers a paused task: "approve", "deny", "done" or "cancel". Returns the brain's message. */
    fun decideTask(id: Long, action: String, note: String = "", card: String? = null): String =
        request("POST", "/v1/tasks/$id/${encode(action)}", JSONObject().put("message", note).put("via", TaskNotifications.ANSWERED_VIA).putOpt("card", card?.ifBlank { null }))
            .optString("message")

    fun schedules(): List<Schedule> =
        request("GET", "/v1/schedules").getJSONArray("schedules").objects().map {
            Schedule(
                id = it.getLong("id"),
                title = it.optString("title"),
                instructions = it.optString("instructions"),
                description = it.optString("description"),
                nextRun = if (it.isNull("next_run")) null else it.optDouble("next_run"),
                enabled = it.optInt("enabled", 1) == 1,
            )
        }

    /** Creates a schedule from a plain-English time like "weekdays 08:00"; returns the confirmation. */
    fun createSchedule(instructions: String, whenText: String, title: String = ""): String =
        request(
            "POST", "/v1/schedules",
            JSONObject().put("instructions", instructions).put("when", whenText).put("title", title),
        ).optString("message")

    fun cancelSchedule(id: Long) {
        request("DELETE", "/v1/schedules/$id")
    }

    fun memory(): List<MemoryEntity> =
        request("GET", "/v1/memory").optJSONArray("entities")?.objects().orEmpty().map {
            MemoryEntity(it.optString("name"), it.optString("entityType"), it.optJSONArray("observations")?.strings().orEmpty())
        }

    fun addMemory(entity: String, fact: String) {
        request("POST", "/v1/memory/add", JSONObject().put("entity", entity).put("fact", fact))
    }

    fun editMemory(entity: String, old: String, fact: String): String? =
        MemoryWarning.from(request("POST", "/v1/memory/edit", JSONObject().put("entity", entity).put("old", old).put("new", fact)))

    fun deleteMemory(entity: String, fact: String? = null): String? {
        val body = JSONObject().put("entity", entity)
        fact?.let { body.put("fact", it) }
        return MemoryWarning.from(request("POST", "/v1/memory/delete", body))
    }

    fun memoryText(): MemoryTextDoc = MemoryText.doc(request("GET", "/v1/memory/text"))

    fun saveMemoryText(text: String, version: String, confirmLargeDelete: Boolean = false): MemoryTextSave {
        val body = JSONObject().put("text", text).put("version", version)
        if (confirmLargeDelete) body.put("confirm_large_delete", true)
        return memoryTextChange("PUT", "/v1/memory/text", body)
    }

    fun memoryVersions(): List<MemoryVersion> =
        request("GET", "/v1/memory/versions").optJSONArray("versions")?.objectsOnly().orEmpty().map { MemoryText.version(it) }

    fun memoryVersionText(id: Int): String = request("GET", "/v1/memory/versions/$id").optString("text")

    fun rollbackMemory(id: Int, version: String?): MemoryTextSave {
        val body = JSONObject()
        version?.let { body.put("version", it) }
        return memoryTextChange("POST", "/v1/memory/versions/$id/rollback", body)
    }

    private fun memoryTextChange(method: String, path: String, body: JSONObject): MemoryTextSave =
        try {
            MemoryText.saved(request(method, path, body))
        } catch (error: ArtyException) {
            MemoryText.refusal(error) ?: throw error
        }

    fun held(): List<HeldItem> =
        exchangeJson("GET", "/v1/held", quickTimeoutMs).optJSONArray("held")?.objectsOnly().orEmpty().mapNotNull {
            if (it.optString("id").isBlank()) return@mapNotNull null
            HeldItem(
                id = it.getString("id"),
                tool = it.optString("tool"),
                kind = it.optString("kind"),
                summary = it.optString("summary"),
                state = it.optString("state"),
                secondsLeft = if (it.has("seconds_left") && !it.isNull("seconds_left")) it.optDouble("seconds_left") else null,
            )
        }

    fun undoHeld(id: String): UndoOutcome {
        if (!HELD_ID.matches(id)) throw ArtyException(-1, "That isn't something Arty is holding.")
        return try {
            request("POST", "/v1/held/${encode(id)}/undo", JSONObject())
            UndoOutcome.Stopped
        } catch (error: ArtyException) {
            when (error.status) {
                HTTP_CONFLICT -> UndoOutcome.TooLate
                HTTP_NOT_FOUND -> UndoOutcome.Gone
                else -> throw error
            }
        }
    }

    fun undoList(): UndoList {
        val json = request("GET", "/v1/undo")
        val items = json.optJSONArray("items")?.objectsOnly().orEmpty().map {
            UndoEntry(
                id = it.optString("id"),
                kind = it.optString("kind"),
                what = it.optString("what"),
                state = it.optString("state"),
                canUndo = it.optBoolean("can_undo"),
                created = it.optDouble("created", 0.0),
                secondsLeft = if (it.isNull("seconds_left")) null else it.optDouble("seconds_left"),
            )
        }
        return UndoList(items, json.optInt("window_minutes"))
    }

    fun undoEntry(id: String): String {
        if (!HELD_ID.matches(id)) throw ArtyException(-1, "That isn't something Arty can undo.")
        return request("POST", "/v1/undo/$id", JSONObject()).optString("message")
    }

    fun checkIns(): List<CheckIn> =
        request("GET", "/v1/check-ins").optJSONArray("check_ins")?.objectsOnly().orEmpty().map { it.toCheckIn() }

    fun checkInsWaiting(): List<CheckInWaiting> =
        request("GET", "/v1/check-ins/waiting").optJSONArray("waiting")?.objectsOnly().orEmpty().map { it.toCheckInWaiting() }

    fun startCheckIn(id: Long, due: Double?, byCall: Boolean): CheckInStart {
        val answer = request("POST", "/v1/check-ins/$id/start", JSONObject().putOpt("due", due).put("by", if (byCall) "call" else "chat"))
        val chatId = ChatIds.plain(answer.optString("chat_id")) ?: throw ArtyException(-1, "Arty sent a chat this app can't open.")
        return CheckInStart(chatId, answer.optString("opening"))
    }

    fun stepCheckIn(id: Long, step: String, due: Double? = null): CheckIn =
        request("POST", "/v1/check-ins/$id/${encode(step)}", JSONObject().putOpt("due", due)).toCheckIn()

    fun deleteCheckIn(id: Long) {
        request("DELETE", "/v1/check-ins/$id")
    }

    fun reportCheckInApp(app: String, calls: Boolean, inCall: Boolean) {
        request("POST", "/v1/check-ins/app", JSONObject().put("app", app).put("calls", calls).put("in_call", inCall))
    }

    fun isQuietNow(): Boolean =
        request("GET", "/v1/quiet-hours").opt("quiet_now") as? Boolean ?: throw ArtyException(-1, "Arty didn't say whether it's quiet hours.")

    private fun JSONObject.toCheckIn() = CheckIn(
        id = optLong("id"),
        about = optString("about"),
        way = optString("way"),
        whenText = optString("when"),
        isPaused = optBoolean("paused"),
        isOnceAWeek = optBoolean("once_a_week_for_now"),
        next = if (isNull("next")) null else optDouble("next"),
        waiting = optJSONObject("waiting")?.toCheckInWaiting(),
    )

    private fun JSONObject.toCheckInWaiting() = CheckInWaiting(
        id = optLong("id"),
        title = optString("title"),
        due = optDouble("due", 0.0),
        phase = optString("phase"),
        way = optString("way"),
        until = if (isNull("until")) null else optDouble("until"),
        asksToGoOn = optBoolean("asks_to_go_on"),
    )

    fun ownPcView(): OwnPcView = request("GET", "$OWN_PC_PATH?via=${TaskNotifications.ANSWERED_VIA}").toOwnPcView()

    fun handBackPc(): OwnPcView = request("POST", "$OWN_PC_PATH/hand-back", fromThisApp()).toOwnPcView()

    override fun openPcSession(): String {
        val ticket = request("POST", "$OWN_PC_PATH/tickets", fromThisApp()).getString("ticket")
        return request("POST", "$OWN_PC_PATH/sessions", fromThisApp().put("ticket", ticket)).getString("session")
    }

    override fun pcPicture(session: String, after: String): PcPicture? {
        var mark = ""
        val bytes = exchange(
            "GET", "$OWN_PC_PATH/frame?after=${encode(after)}", PC_FRAME_TIMEOUT_MS,
            prepare = { it.setRequestProperty(PC_SESSION_HEADER, session) },
            onAnswer = { mark = it.getHeaderField(PC_MARK_HEADER).orEmpty() },
        ) { }
        return if (bytes.isEmpty()) null else PcPicture(bytes, mark)
    }

    override fun sendPcInput(session: String, number: Int, events: List<PcEvent>) {
        val steps = JSONArray().also { list -> events.forEach { list.put(it.toJson()) } }
        inPcSession(session, "input", PC_INPUT_TIMEOUT_MS, JSONObject().put("n", number).put("events", steps))
    }

    override fun stepPc(session: String, step: String): OwnPcView = inPcSession(session, step, PC_STEP_TIMEOUT_MS, JSONObject()).toOwnPcView()

    private fun inPcSession(session: String, part: String, timeoutMs: Int, body: JSONObject): JSONObject =
        exchangeJson("POST", "$OWN_PC_PATH/$part", timeoutMs, body, mapOf(PC_SESSION_HEADER to session))

    private fun fromThisApp() = JSONObject().put("via", TaskNotifications.ANSWERED_VIA)

    private fun JSONObject.toOwnPcView() = OwnPcView(optBoolean("enabled"), optString("state"), optStringOrNull("holder").orEmpty(), optBoolean("here"))

    fun withKey(apiKey: String): ArtyClient {
        if (apiKey.isEmpty() || apiKey.any { it !in KEY_CHARACTERS }) throw ArtyException(-1, "A key has only plain letters, digits and signs.", neverSent = true)
        return ArtyClient(config.copy(apiKey = apiKey), connectTimeoutMs, readTimeoutMs, uploadTimeoutMs, quickTimeoutMs, clockMs, networkNow)
    }

    fun settingsOverview(): SettingsOverview = SettingsOverview.fromJson(request("GET", SETTINGS_PATH))

    fun settingsGroup(group: String): SettingsGroup = SettingsGroup.fromJson(request("GET", "$SETTINGS_PATH/${encode(group)}"))

    fun saveSettings(group: String, revision: String, values: Map<String, Any?>, yes: SettingsYes?): SettingsGroup {
        val change = fromThisApp().put("revision", revision).put("values", PlainJson.write(values))
        return SettingsGroup.fromJson(request("PUT", "$SETTINGS_PATH/${encode(group)}", change.withYes(yes)))
    }

    fun testConnection(id: String, provider: Map<String, Any?>, agreed: List<String>): String {
        val asked = JSONObject().put("id", id).put("provider", PlainJson.write(provider))
        if (agreed.isNotEmpty()) asked.put("agreed", PlainJson.write(agreed))
        return request("POST", "$SETTINGS_PATH/connections/test", asked).optString("message")
    }

    fun settingsVersions(): List<SettingsVersion> =
        request("GET", "$SETTINGS_PATH/versions").optJSONArray("versions")?.objectsOnly().orEmpty().map(SettingsVersion::fromJson)

    fun undoSettings(version: Long, keys: Map<String, String>, yes: SettingsYes?): SettingsGroup {
        val typed = PlainJson.write(keys)
        val revision = request("POST", "$SETTINGS_PATH/versions/$version/check", JSONObject().put("keys", typed)).optString("revision")
        val change = fromThisApp().put("revision", revision).put("keys", typed)
        return SettingsGroup.fromJson(request("POST", "$SETTINGS_PATH/versions/$version/undo", change.withYes(yes)))
    }

    private fun JSONObject.withYes(yes: SettingsYes?): JSONObject =
        if (yes == null) this else put("agreed", PlainJson.write(yes.agree ?: yes.sentences)).put("owner_key", yes.ownerKey)

    fun onlineModels(): List<OnlineModel> = OnlineTrust.modelsIn(request("GET", ONLINE_MODELS_PATH))

    fun trustOnlineModel(model: OnlineModel, isTrusted: Boolean, yes: SettingsYes?) {
        val change = JSONObject().put("model", model.model).put("trusted", isTrusted)
        request("PUT", "$ONLINE_MODELS_PATH/${encode(model.provider)}/trust", change.withYes(yes))
    }

    fun extraRuntimes(model: String): ExtraRuntimes =
        ExtraRuntimes.fromJson(request("GET", if (model.isEmpty()) EXTRA_RUNTIMES_PATH else "$EXTRA_RUNTIMES_PATH?model=${encode(model)}"))

    fun checkExtraRuntimes(model: String): ExtraRuntimes {
        val asked = JSONObject().put("action", "check")
        if (model.isNotEmpty()) asked.put("model", model)
        return ExtraRuntimes.fromJson(request("POST", EXTRA_RUNTIMES_PATH, asked))
    }

    fun installExtraRuntime(id: String, agree: String?) {
        request("POST", EXTRA_RUNTIMES_PATH, JSONObject().put("action", "install").put("id", id).putOpt("agreed", agree))
    }

    fun useExtraRuntime(id: String, model: String) {
        request("POST", EXTRA_RUNTIMES_PATH, JSONObject().put("action", "use").put("id", id).put("model", model))
    }

    fun useNormalRuntime(model: String) {
        request("POST", EXTRA_RUNTIMES_PATH, JSONObject().put("action", "normal").put("model", model))
    }

    fun engineModels(): EngineModels = try {
        EngineModels.fromJson(request("GET", ENGINE_MODELS_PATH))
    } catch (error: ArtyException) {
        throw if (error.status == HTTP_NOT_FOUND) ArtyException(HTTP_NOT_FOUND, EngineModels.TOO_OLD) else error
    }

    fun modelDownload(): ModelDownload? = ModelDownload.runningIn(PlainJson.readObject(request("GET", "$ENGINE_MODELS_PATH/download")))

    fun changeEngineModel(action: String, model: String, agree: String?, card: String? = null): String {
        val change = JSONObject().put("action", action).put("model", model).putOpt("agreed", agree)
        if (card != null) change.put("card", card).put("via", TaskNotifications.ANSWERED_VIA)
        val answer = exchangeJson("POST", ENGINE_MODELS_PATH, readTimeoutMs, change, beforeSending = { })
        return answer.optStringOrNull("warning").orEmpty()
    }

    fun wait(): WaitInfo {
        return exchangeJson("GET", "/v1/wait", quickTimeoutMs).toWaitInfo()
    }

    private fun JSONObject.toWaitInfo() = WaitInfo(
        delayed = optBoolean("delayed"),
        reason = optStringOrNull("reason").orEmpty(),
        estimateSeconds = if (has("estimate_seconds") && !isNull("estimate_seconds")) optInt("estimate_seconds") else null,
        words = optStringOrNull("words")?.ifBlank { null },
        isBusy = optBoolean("busy", true),
    )

    fun later(): LaterPage {
        val json = request("GET", "/v1/later")
        val items = json.optJSONArray("items")?.objects().orEmpty().map {
            LaterItem(
                id = it.opt("id")?.toString().orEmpty(),
                message = it.optString("message"),
                status = it.optString("status"),
                answer = it.optStringOrNull("answer"),
                created = it.optDouble("created", 0.0),
                stateWords = it.optStringOrNull("state_words")?.ifBlank { null },
                place = (it.opt("place") as? Number)?.toInt(),
            )
        }
        val jobs = json.optJSONArray("jobs")?.objectsOnly().orEmpty().map {
            LaterJob(
                id = it.optLong("id"),
                title = it.optString("title"),
                status = it.optString("status"),
                stateWords = it.optStringOrNull("state_words")?.ifBlank { null },
                answer = it.optStringOrNull("answer")?.ifBlank { null },
                created = it.optDouble("created", 0.0),
            )
        }
        return LaterPage(items, jobs)
    }

    fun answerNext(id: String) {
        if (!HELD_ID.matches(id)) throw ArtyException(-1, "That isn't something Arty has queued.")
        request("POST", "/v1/later/${encode(id)}/front", JSONObject())
    }

    fun cancelLater(id: String): Boolean {
        if (!HELD_ID.matches(id)) throw ArtyException(-1, "That isn't something Arty has queued.")
        return try {
            request("DELETE", "/v1/later/${encode(id)}")
            true
        } catch (error: ArtyException) {
            if (error.status != HTTP_CONFLICT) throw error
            false
        }
    }

    fun shares(): List<ShareLink> =
        request("GET", "/v1/shares").optJSONArray("shares")?.objectsOnly().orEmpty().map { it.toShareLink() }

    fun createShare(kind: String, sourceId: String, hours: Int): ShareLink {
        if (!SHARE_ID.matches(sourceId)) throw ArtyException(-1, "That isn't something Arty can share.")
        val body = JSONObject().put("kind", kind).put("id", sourceId.toLong()).put("hours", hours)
        return request("POST", "/v1/shares", body).toShareLink()
    }

    fun revokeShare(id: String) {
        if (!SHARE_ID.matches(id)) throw ArtyException(-1, "That isn't one of Arty's share links.")
        request("DELETE", "/v1/shares/${encode(id)}")
    }

    private fun JSONObject.toShareLink() = ShareLink(
        id = opt("id")?.toString().orEmpty(),
        title = optString("title"),
        expires = optDouble("expires", 0.0),
        url = optStringOrNull("url").orEmpty(),
        reach = optStringOrNull("reach").orEmpty(),
    )

    fun learnedFacts(offset: Int, limit: Int = Learned.PAGE_SIZE): LearnedPage {
        val json = request("GET", "/v1/memory/facts?offset=$offset&limit=$limit")
        val raw = json.optJSONArray("facts")?.objectsOnly().orEmpty()
        val facts = raw.mapNotNull {
            val fact = it.optStringOrNull("fact") ?: return@mapNotNull null
            val learned = (it.opt("learned") as? Number)?.toDouble() ?: return@mapNotNull null
            LearnedFact(it.optString("entity"), fact, learned, it.optStringOrNull("source"))
        }
        val untimedReached = raw.any { !it.has("learned") || it.isNull("learned") }
        val next = if (json.has("next_offset") && !json.isNull("next_offset")) json.optInt("next_offset") else null
        return LearnedPage(facts, next.takeUnless { untimedReached })
    }

    fun memoryOrigins(): MemoryOrigins {
        val cameFrom = mutableMapOf<Pair<String, String>, String?>()
        var offset: Int? = 0
        while (offset != null) {
            val json = request("GET", "/v1/memory/facts?offset=$offset&limit=${MemoryOrigins.PAGE_SIZE}")
            for (item in json.optJSONArray("facts")?.objectsOnly().orEmpty()) {
                val fact = item.optStringOrNull("fact") ?: continue
                if (item.has("came_from")) cameFrom[item.optString("entity") to fact] = item.optStringOrNull("came_from")?.ifBlank { null }
            }
            val reached = offset
            offset = (json.opt("next_offset") as? Number)?.toInt()?.takeIf { it > reached }
        }
        return MemoryOrigins(cameFrom)
    }

    fun forgetRecent(minutes: Int): ForgetResult {
        if (minutes !in ForgetWindow.MIN_MINUTES..ForgetWindow.MAX_MINUTES) throw ArtyException(-1, ForgetWindow.RANGE_HINT)
        val json = request("POST", "/v1/memory/forget-recent", JSONObject().put("minutes", minutes))
        return ForgetResult(json.optInt("removed"), json.optJSONArray("entities_removed")?.strings().orEmpty(), MemoryWarning.from(json))
    }

    fun rate(reply: String, rating: String, message: String?, note: String? = null): RatingOutcome {
        val body = JSONObject().put("reply", reply).put("rating", rating).put("client", RATING_CLIENT)
        message?.takeIf { it.isNotBlank() }?.let { body.put("message", it) }
        note?.let { body.put("note", it) }
        return try {
            val json = request("POST", "/v1/ratings", body)
            RatingOutcome.Saved(if (json.has("id") && !json.isNull("id")) json.optLong("id") else null)
        } catch (error: ArtyException) {
            if (!Ratings.isQuietRefusal(error)) throw error
            RatingOutcome.Refused
        }
    }

    fun removeRating(id: Long) {
        try {
            request("DELETE", "/v1/ratings/$id")
        } catch (error: ArtyException) {
            if (error.status != HTTP_NOT_FOUND) throw error
        }
    }

    fun remoteSessions(): List<RemoteSession> =
        request("GET", "/v1/remote/sessions").optJSONArray("sessions")?.objects().orEmpty().map { it.toRemoteSession() }

    fun remoteEvents(sessionId: String, after: Long, waitSeconds: Int = 0): RemoteEvents {
        val wait = waitSeconds.coerceIn(0, MAX_REMOTE_WAIT_SECONDS)
        val json = exchangeJson("GET", "${remotePath(sessionId, "events")}?after=$after&wait=$wait", (wait + REMOTE_WAIT_GRACE_SECONDS) * 1000)
        return RemoteEvents(
            events = json.optJSONArray("events")?.objects().orEmpty().map { it.toRemoteEvent() },
            next = json.optLong("next", after),
            ended = json.optBoolean("ended"),
            missed = json.optBoolean("missed"),
            session = json.optJSONObject("session")?.toRemoteSession(),
        )
    }

    fun remoteMessage(sessionId: String, text: String) {
        request("POST", remotePath(sessionId, "messages"), JSONObject().put("text", text))
    }

    fun remoteAnswer(sessionId: String, requestId: String, allow: Boolean) {
        request("POST", remotePath(sessionId, "answers"), JSONObject().put("request_id", requestId).put("allow", allow))
    }

    fun remoteInterrupt(sessionId: String) {
        request("POST", remotePath(sessionId, "interrupt"), JSONObject())
    }

    private fun remotePath(sessionId: String, action: String): String {
        if (!RemoteView.isSessionId(sessionId)) throw ArtyException(-1, "That isn't an Arty CLI session.")
        return "/v1/remote/sessions/$sessionId/$action"
    }

    private fun JSONObject.toRemoteSession() = RemoteSession(
        id = optString("id"),
        name = optString("name"),
        folder = optString("folder"),
        model = optString("model"),
        mode = optString("mode"),
        waitingFor = optJSONArray("waiting_for")?.objects().orEmpty().map {
            PermissionRequest(it.optString("request_id"), it.optString("tool"), it.optString("text"))
        },
        title = optString("title"),
    )

    private fun JSONObject.toRemoteEvent() = RemoteEvent(
        seq = optLong("seq"),
        type = optString("type"),
        text = optString("text"),
        tool = optString("tool"),
        requestId = optString("request_id"),
        by = optString("by"),
        allow = if (has("allow") && !isNull("allow")) optBoolean("allow") else null,
        history = optBoolean("history"),
    )

    private fun request(method: String, path: String, body: JSONObject? = null): JSONObject = exchangeJson(method, path, readTimeoutMs, body)

    private fun exchangeJson(method: String, path: String, timeoutMs: Int, body: JSONObject? = null, headers: Map<String, String> = emptyMap(),
                             beforeSending: ((HttpURLConnection) -> Unit)? = null): JSONObject {
        val bytes = body?.toString()?.toByteArray()
        val prepare = { connection: HttpURLConnection ->
            headers.forEach(connection::setRequestProperty)
            if (bytes != null) {
                if (beforeSending != null) connection.setFixedLengthStreamingMode(bytes.size)
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
            }
        }
        val text = exchange(method, path, timeoutMs, prepare = prepare) { connection ->
            beforeSending?.invoke(connection)
            if (bytes != null) connection.outputStream.use { it.write(bytes) }
        }.decodeToString()
        return try {
            if (text.isBlank()) JSONObject() else JSONObject(text)
        } catch (error: JSONException) {
            throw ArtyException(UNREADABLE_REPLY, NOT_UNDERSTOOD)
        }
    }

    private fun exchange(
        method: String, path: String, timeoutMs: Int, into: OutputStream? = null, prepare: (HttpURLConnection) -> Unit = { },
        onAnswer: (HttpURLConnection) -> Unit = { }, send: (HttpURLConnection) -> Unit,
    ): ByteArray {
        val proof = if (isPlainHttp()) proofInUse() ?: newProof() else null
        return try {
            exchangeWith(method, path, timeoutMs, into, withKey = true, prepare, onAnswer) { connection ->
                if (proof != null) KnownNetworks.refuseUnlessSame(proof.network, networkNow())
                send(connection)
            }
        } catch (error: ArtyException) {
            if (error.status in AUTH_FAILURES) brainProof = null
            throw error
        }
    }

    fun confirmBrainBeforeSharingKey() {
        if (isPlainHttp()) requireProvenIdentity()
    }

    private fun proofInUse(): BrainProof? =
        brainProof?.takeIf { clockMs() - it.atMs < IDENTITY_PROOF_LIFETIME_MS && it.network == networkNow() }

    private fun newProof(): BrainProof {
        val network = networkNow()
        requireProvenIdentity()
        return BrainProof(clockMs(), network).also { brainProof = it }
    }

    private fun isPlainHttp(): Boolean = config.baseUrl.trim().startsWith("http://", ignoreCase = true)

    private fun requireProvenIdentity() {
        val nonce = newNonce()
        val reply = try {
            exchangeWith("GET", "$IDENTITY_PATH?nonce=$nonce", readTimeoutMs, into = null, withKey = false) { }.decodeToString()
        } catch (error: ArtyException) {
            if (error.status == 0) throw error
            throw ArtyException(IDENTITY_NOT_PROVEN, "The server at ${config.baseUrl} can't prove it's your Arty, so the key wasn't sent. Update Arty's brain, or use its https address.")
        }
        val proofs = try {
            JSONObject(reply).optJSONArray("proofs")?.let { list -> (0 until list.length()).map { list.optString(it) } }.orEmpty()
        } catch (error: JSONException) {
            emptyList()
        }
        if (config.apiKey.isEmpty() || acceptedProofs(config.apiKey, nonce).none { it in proofs }) {
            throw ArtyException(IDENTITY_NOT_PROVEN, "The server at ${config.baseUrl} isn't your Arty (it couldn't prove it knows the key), so the key wasn't sent. On another Wi-Fi, use Arty's https address.")
        }
    }

    private fun refuseUnlessHeadersWait(connection: HttpURLConnection) {
        val address = connection.url.toURI().toASCIIString().length
        val headers = connection.requestProperties.entries.sumOf { (name, values) -> values.sumOf { name.length + it.length + HEADER_MARKS } }
        if (address + config.apiKey.length + headers > LONGEST_WAITING_HEADERS) throw ArtyException(0, KnownNetworks.TOO_LONG, neverSent = true)
    }

    private fun connectBeforeSending(connection: HttpURLConnection) {
        try {
            connection.connect()
        } catch (error: IOException) {
            throw ArtyException(0, "Can't reach Arty (${error.message ?: error.javaClass.simpleName}). Check your connection.", neverSent = true)
        }
    }

    private fun exchangeWith(
        method: String, path: String, timeoutMs: Int, into: OutputStream?, withKey: Boolean, prepare: (HttpURLConnection) -> Unit = { },
        onAnswer: (HttpURLConnection) -> Unit = { }, send: (HttpURLConnection) -> Unit,
    ): ByteArray {
        val connection = try {
            URI(config.baseUrl.trimEnd('/') + path).toURL().openConnection() as HttpURLConnection
        } catch (error: IllegalArgumentException) {
            throw ArtyException(0, "Bad server address: ${config.baseUrl}", neverSent = true)
        } catch (error: java.net.URISyntaxException) {
            throw ArtyException(0, "Bad address: ${config.baseUrl.trimEnd('/')}$path", neverSent = true)
        }
        try {
            connection.requestMethod = method
            connection.connectTimeout = minOf(connectTimeoutMs, timeoutMs)
            connection.readTimeout = timeoutMs
            connection.instanceFollowRedirects = false
            if (isPlainHttp()) KnownNetworks.useOnlyOnce(connection)
            if (withKey) connection.setRequestProperty("Authorization", "Bearer ${config.apiKey}")
            connection.setRequestProperty("Accept", if (into == null) "application/json" else "*/*")
            if (withKey && config.accessClientId.isNotEmpty()) {
                connection.setRequestProperty("CF-Access-Client-Id", config.accessClientId)
                connection.setRequestProperty("CF-Access-Client-Secret", config.accessClientSecret)
            }
            prepare(connection)
            if (withKey && isPlainHttp()) refuseUnlessHeadersWait(connection)
            connectBeforeSending(connection)
            send(connection)
            val status = connection.responseCode
            if (status in REDIRECTS) throw redirectFailure(status, connection.getHeaderField("Location"))
            if (status >= 400) {
                val text = connection.errorStream?.bufferedReader()?.use { it.readText() }.orEmpty()
                val message = errorMessage(status, text)
                throw ArtyException(status, if (status == 404 && into != null) "That file has expired: Arty keeps files for 24 hours." else message.text, fromBrain = message.fromBrain, body = text)
            }
            onAnswer(connection)
            if (into != null) {
                connection.inputStream.use { it.copyTo(into) }
                return ByteArray(0)
            }
            return connection.inputStream.use { it.readBytes() }
        } catch (error: IOException) {
            throw ArtyException(0, "Can't reach Arty (${error.message ?: error.javaClass.simpleName}). Check your connection.")
        } finally {
            connection.disconnect()
        }
    }

    private fun redirectFailure(status: Int, location: String?): ArtyException =
        if (pointsAtAccessLogin(location)) ArtyException(CLOUDFLARE_REFUSED, Problem.ACCESS_LAPSED, accessLapsed = true)
        else ArtyException(status, "Arty's address sent the app somewhere else. Use its full https address in Brain connection.")

    private fun pointsAtAccessLogin(location: String?): Boolean {
        val target = try {
            URI(location ?: return false)
        } catch (error: java.net.URISyntaxException) {
            return false
        }
        return target.host?.lowercase()?.endsWith(ACCESS_HOST_SUFFIX) == true || target.path?.contains(ACCESS_PATH) == true
    }

    private class ErrorText(val text: String, val fromBrain: Boolean)

    private fun errorMessage(status: Int, text: String): ErrorText {
        val fromBrain = try {
            JSONObject(text).optJSONObject("error")?.optString("message")?.takeIf { it.isNotBlank() }
                ?: JSONObject(text).optString("message").takeIf { it.isNotBlank() }
        } catch (error: JSONException) {
            null
        }
        return when {
            fromBrain != null -> ErrorText(fromBrain, true)
            status == 401 || status == 403 -> ErrorText("Access refused. The app's keys may have been changed.", false)
            status in 502..530 -> ErrorText("Arty's server isn't answering. The machine running its brain may be off.", false)
            else -> ErrorText("Request failed (HTTP $status).", false)
        }
    }

    private fun JSONObject.toTask(): ArtyTask {
        val waiting = optJSONObject("waiting")
        return ArtyTask(
            id = getLong("id"),
            title = optString("title"),
            instructions = optString("instructions"),
            status = optString("status"),
            result = optStringOrNull("result"),
            waitingKind = waiting?.optStringOrNull("kind"),
            waitingMessage = waiting?.optStringOrNull("message"),
            updated = optDouble("updated", 0.0),
            waitingCard = waiting?.optStringOrNull("card"),
        )
    }

    private fun encode(value: String) = URLEncoder.encode(value, "UTF-8")

    private fun encodedFileName(name: String): String {
        val whole = encode(name)
        if (whole.length <= LONGEST_FILE_NAME) return whole
        val ending = encode(name.substring(name.lastIndexOf('.').coerceAtLeast(0))).takeIf { it.length <= LONGEST_ENDING }.orEmpty()
        val start = StringBuilder()
        var at = 0
        while (at < name.length) {
            val next = name.offsetByCodePoints(at, 1)
            val letter = encode(name.substring(at, next))
            if (start.length + letter.length + ending.length > LONGEST_FILE_NAME) break
            start.append(letter)
            at = next
        }
        return start.append(ending).toString()
    }

    companion object {
        private const val HEADER_MARKS = 4
        private const val LONGEST_WAITING_HEADERS = 7 * 1024
        private const val LONGEST_FILE_NAME = 1024
        private const val LONGEST_ENDING = 64
        private const val UNNAMED_DOWNLOAD = "arty-file"
        private const val THINKING_FIELD = "arty_thinking"
        private const val CONFIDENCE_FIELD = "arty_confidence"
        private const val TURN_ID_FIELD = "turn_id"
        private const val SCREEN_FEATURE = "screen_steps"
        private const val WORK_APPS_FIELD = "work_apps"
        internal const val NOT_TYPED_FIELD = "not_typed"
        private val SPOKEN_FIELDS = listOf("arty_spoken", "arty_quick_first", "arty_busy_voice")
        private const val STEPS_FIELD = "arty_steps"
        private const val LIVE_CAMERA_FIELD = "live_camera"
        private const val SPEAKING_VOICE_PATH = "/v1/speaking-voice"
        private const val SPEECH_PATH = "/v1/speech"
        private const val SPEECH_TIMEOUT_MS = 10_000
        private const val SPEAKER_MODEL_PATH = "/v1/voice/speaker-model"
        private const val SPEAKER_MODEL_SETTING = "VOICE_ID_MODEL"
        private const val LIVE_CAMERA_PATH = "/v1/live-camera"
        private const val LIVE_CAMERA_TIMEOUT_MS = 10_000
        private const val NOT_UNDERSTOOD = "Arty sent a reply this app doesn't understand."
        private const val TIMELINE_KEY = "timeline"
        private const val CHAT_HEADER = "X-Arty-Chat-Id"

        fun downloadName(link: String): String =
            plainName(link.substringBefore('?').substringBefore('#').substringAfterLast('/')).ifBlank { UNNAMED_DOWNLOAD }

        private fun plainName(name: String): String = try {
            URLDecoder.decode(name.replace("+", "%2B"), "UTF-8")
        } catch (error: IllegalArgumentException) {
            name
        }

        const val MAX_UPLOAD_BYTES = 95L * 1024 * 1024 // the brain's limit, set by Cloudflare's 100 MB cap
        const val UNREADABLE_REPLY = -1
        const val IDENTITY_NOT_PROVEN = -2
        private const val CLOUDFLARE_REFUSED = 403
        private const val QUICK_TIMEOUT_MS = 3_000
        private const val ACCESS_HOST_SUFFIX = "cloudflareaccess.com"
        private const val ACCESS_PATH = "/cdn-cgi/access/"
        private const val OWN_PC_PATH = "/v1/own-pc"
        private const val SETTINGS_PATH = "/v1/settings"
        private const val ONLINE_MODELS_PATH = "/v1/online-models"
        private const val EXTRA_RUNTIMES_PATH = "/v1/engine/extra-runtimes"
        private const val ENGINE_MODELS_PATH = "/v1/engine/models"
        private val KEY_CHARACTERS = '!'..'~'
        private const val PC_SESSION_HEADER = "X-Arty-Pc-Session"
        private const val PC_MARK_HEADER = "X-Arty-Pc-Picture"
        private const val PC_FRAME_TIMEOUT_MS = 15_000
        private const val PC_INPUT_TIMEOUT_MS = 12_000
        private const val PC_STEP_TIMEOUT_MS = 60_000
        private const val HTTP_CONFLICT = 409
        private const val HTTP_NOT_FOUND = 404
        private const val RATING_CLIENT = "android"
        private val HELD_ID = Regex("""[A-Za-z0-9_-]{1,100}""")
        private val SHARE_ID = Regex("""[0-9]{1,12}""")
        private const val IDENTITY_PATH = "/v1/identity"
        internal const val IDENTITY_PROOF_LIFETIME_MS = 5 * 60 * 1000L
        private const val NANOS_PER_MILLI = 1_000_000L
        private val AUTH_FAILURES = setOf(401, 403)
        private const val NONCE_BYTES = 16
        private const val MAX_REMOTE_WAIT_SECONDS = 20
        private const val REMOTE_WAIT_GRACE_SECONDS = 15
        private const val HMAC = "HmacSHA256"
        private const val SHA256 = "SHA-256"
        private val REDIRECTS = 300..399
        private val random = SecureRandom()

        private fun newNonce(): String = ByteArray(NONCE_BYTES).also { random.nextBytes(it) }.toHex()

        fun acceptedProofs(key: String, nonce: String): List<String> =
            listOf(identityProof(key, nonce), identityProof(sha256Hex(key), nonce))

        private fun sha256Hex(text: String): String = MessageDigest.getInstance(SHA256).digest(text.toByteArray()).toHex()

        fun identityProof(key: String, nonce: String): String {
            val mac = Mac.getInstance(HMAC).apply { init(SecretKeySpec(key.toByteArray(), HMAC)) }
            return mac.doFinal("arty-identity:$nonce".toByteArray()).toHex()
        }

        private fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }
        const val DOWNLOAD_PATH = "/arty-files/"
        private val ARTY_FILE_PATH = Regex("""/arty-files/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[^/?#]+$""")
    }
}

/** Plain text, or OpenAI-style content parts when files are attached. */
private fun ChatMessage.toJson(): JSONObject {
    val json = JSONObject().put("role", role).put("content", contentJson())
    sentAtSeconds?.let { json.put("time", it) }
    if (!isTyped) json.put(ArtyClient.NOT_TYPED_FIELD, true)
    return json
}

private fun ChatMessage.contentJson(): Any {
    if (attachments.isEmpty()) return content
    val parts = JSONArray()
    if (content.isNotBlank()) parts.put(JSONObject().put("type", "text").put("text", content))
    attachments.forEach { parts.put(JSONObject().put("type", "file").put("file", JSONObject().put("file_id", it.fileId).put("filename", it.name))) }
    return parts
}

private fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }

private fun JSONArray.objectsOnly(): List<JSONObject> = (0 until length()).mapNotNull { optJSONObject(it) }

private fun JSONArray.strings(): List<String> = (0 until length()).map { getString(it) }

private fun JSONObject.optStringOrNull(key: String): String? =
    if (has(key) && !isNull(key)) getString(key) else null
