package app.arty.core

import org.json.JSONObject
import kotlin.math.ceil

data class HeldItem(
    val id: String,
    val tool: String,
    val kind: String,
    val summary: String,
    val state: String,
    val secondsLeft: Double?,
)

object HeldView {
    private val CAN_STOP_STATES = setOf("waiting", "counting")

    fun toShow(items: List<HeldItem>): List<HeldItem> = items.filter { it.state in CAN_STOP_STATES }

    fun line(item: HeldItem, elapsedSeconds: Double = 0.0): String {
        val verb = if (item.kind == "delete") "Deleting" else "Sending"
        val what = item.summary.ifBlank { if (item.kind == "delete") "something" else "a message" }
        val left = item.secondsLeft?.minus(elapsedSeconds) ?: return "$verb once the reply ends: $what"
        if (left <= 0) return "$verb now: $what"
        val seconds = ceil(left).toInt()
        return "$verb in $seconds ${if (seconds == 1) "second" else "seconds"}: $what"
    }

    fun announcement(items: List<HeldItem>): String {
        if (items.isEmpty()) return ""
        val things = if (items.size == 1) "1 thing" else "${items.size} things"
        return "Arty is holding $things. Undo is available."
    }

    fun pastCountdown(item: HeldItem, elapsedSeconds: Double): Boolean =
        item.secondsLeft?.let { it - elapsedSeconds <= -HeldWatcher.GRACE_SECONDS } ?: false

    fun confirmation(kind: String): String = "Undone. Arty won't ${if (kind == "delete") "delete" else "send"} that."
}

object Problem {
    const val ACCESS_LAPSED = "Cloudflare refused the access id or secret. Tap the speaker button, then Brain connection, and check them."
    const val NO_CONNECTION = "Arty can't be reached right now. Check your connection."
    const val GENERIC = "Arty couldn't do that just now. Try again in a bit."
    private val APP_WORDED_STATUSES = setOf(401, 403) + (300..399) + (502..530)

    fun text(error: ArtyException, whatFailed: String): String = when {
        error.accessLapsed -> ACCESS_LAPSED
        error.fromBrain -> "Arty couldn't $whatFailed just now. Try again in a bit."
        error.status == 0 -> NO_CONNECTION
        error.status < 0 || error.status in APP_WORDED_STATUSES -> error.message ?: GENERIC
        else -> GENERIC
    }
}

class InFlight<K> {
    private val running = mutableSetOf<K>()

    @Synchronized
    fun tryStart(key: K): Boolean = running.add(key)

    @Synchronized
    fun finish(key: K) {
        running.remove(key)
    }

    @Synchronized
    fun isRunning(key: K): Boolean = key in running
}

enum class UndoOutcome { Stopped, TooLate, Gone }

data class WaitInfo(val delayed: Boolean, val reason: String, val estimateSeconds: Int?, val words: String? = null, val isBusy: Boolean = true)

object WaitNote {
    const val LATER_PAGE = "More > Answer later"
    private const val LATER_OFFER = " Arty may offer to answer later: say yes and the answer shows up under $LATER_PAGE."
    private const val SECONDS_PER_MINUTE = 60
    private val REASONS = mapOf(
        "training" to "Arty's computer is busy training",
        "gpu_lock" to "Arty's computer is busy with another job",
        "pc_model" to "Arty's computer is busy running another model",
        "long_job" to "Arty is busy with a long job",
    )

    fun text(info: WaitInfo?): String? {
        if (info == null || !info.delayed) return null
        info.words?.let { return if (info.isBusy) it + LATER_OFFER else it }
        val reason = REASONS[info.reason] ?: "Arty is busy"
        val estimate = info.estimateSeconds?.let { " A reply would take ${estimateWords(it)}." }.orEmpty()
        val offer = if (info.reason in REASONS) LATER_OFFER else ""
        return "$reason, so replies are slow.$estimate$offer"
    }

    fun estimateWords(seconds: Int): String {
        val minutes = (seconds + SECONDS_PER_MINUTE / 2) / SECONDS_PER_MINUTE
        return when {
            minutes < 1 -> "less than a minute"
            minutes == 1 -> "about 1 minute"
            else -> "about $minutes minutes"
        }
    }
}

data class LaterItem(
    val id: String, val message: String, val status: String, val answer: String?, val created: Double,
    val stateWords: String? = null, val place: Int? = null,
)

data class LaterJob(val id: Long, val title: String, val status: String, val stateWords: String?, val answer: String?, val created: Double)

data class LaterPage(val items: List<LaterItem>, val jobs: List<LaterJob>)

object LaterView {
    private val STATUS_WORDS = mapOf(
        "waiting" to "Waiting for Arty's computer to be free",
        "answering" to "Being answered now",
        "done" to "Answered",
        "failed" to "Couldn't be answered",
        "cancelled" to "Cancelled",
        "expired" to "Dropped after waiting too long",
    )
    private val IN_PROGRESS = setOf("waiting", "answering")
    private val JOB_CAN_CANCEL = setOf("queued", "running")
    private val JOB_IN_PROGRESS = JOB_CAN_CANCEL + "waiting"

    fun statusWords(status: String): String = STATUS_WORDS[status] ?: "Unknown state"

    fun state(item: LaterItem): String = item.stateWords ?: statusWords(item.status)

    fun state(job: LaterJob): String = job.stateWords ?: job.status

    fun canCancel(item: LaterItem): Boolean = item.status == "waiting"

    fun canCancel(job: LaterJob): Boolean = job.status in JOB_CAN_CANCEL

    fun canGoFirst(item: LaterItem): Boolean = canCancel(item) && item.place != null && item.place > 1

    fun anyInProgress(items: List<LaterItem>, jobs: List<LaterJob> = emptyList()): Boolean =
        items.any { it.status in IN_PROGRESS } || jobs.any { it.status in JOB_IN_PROGRESS }
}

data class LearnedFact(val entity: String, val fact: String, val learned: Double, val source: String?)

data class LearnedPage(val facts: List<LearnedFact>, val nextOffset: Int?)

object Learned {
    const val PAGE_SIZE = 20
    private const val SECONDS_PER_MINUTE = 60
    private const val MINUTES_PER_HOUR = 60
    private const val HOURS_PER_DAY = 24
    private val SOURCE_WORDS = mapOf(
        "chat" to "picked out of a chat",
        "tool" to "saved by Arty with its memory tools",
        "app" to "added from an app",
    )

    fun line(fact: LearnedFact, nowSeconds: Double): String =
        listOfNotNull(ago(fact.learned, nowSeconds), SOURCE_WORDS[fact.source]).joinToString(", ")

    private fun unitsAgo(count: Long, unit: String): String = "$count $unit${if (count == 1L) "" else "s"} ago"

    private fun ago(learned: Double, nowSeconds: Double): String {
        val minutes = maxOf(0L, ((nowSeconds - learned) / SECONDS_PER_MINUTE).toLong())
        if (minutes < 1) return "just now"
        if (minutes < MINUTES_PER_HOUR) return unitsAgo(minutes, "minute")
        val hours = minutes / MINUTES_PER_HOUR
        if (hours < HOURS_PER_DAY) return unitsAgo(hours, "hour")
        return unitsAgo(hours / HOURS_PER_DAY, "day")
    }
}

class MemoryOrigins(private val cameFrom: Map<Pair<String, String>, String?> = emptyMap()) {
    fun of(entity: String, fact: String): String? {
        val key = entity to fact
        if (key !in cameFrom) return null
        return cameFrom[key]?.replaceFirstChar(Char::titlecase) ?: NO_RECORD
    }

    companion object {
        const val PAGE_SIZE = 200
        private const val NO_RECORD = "No record of where this came from"
    }
}

object ForgetWindow {
    const val MIN_MINUTES = 1
    const val MAX_MINUTES = 1440
    const val DEFAULT_MINUTES = 10
    const val RANGE_HINT = "Enter a whole number of minutes from $MIN_MINUTES to $MAX_MINUTES."
    private val WHOLE_MINUTES = Regex("""\d{1,5}""")

    fun minutes(text: String): Int? {
        val trimmed = text.trim()
        if (!WHOLE_MINUTES.matches(trimmed)) return null
        return trimmed.toInt().takeIf { it in MIN_MINUTES..MAX_MINUTES }
    }

    fun title(minutes: Int): String = if (minutes == 1) "Forget the last minute?" else "Forget the last $minutes minutes?"

    fun summary(removed: Int, names: List<String>, minutes: Int): String {
        val window = if (minutes == 1) "minute" else "$minutes minutes"
        if (removed == 0) return "Arty had learned nothing in the last $window."
        val facts = if (removed == 1) "fact" else "facts"
        val wentToo = when (names.size) {
            0 -> ""
            1 -> " The name ${names.single()} went too."
            else -> " The names ${names.joinToString(", ")} went too."
        }
        return "Forgot $removed $facts from the last $window.$wentToo"
    }
}

data class ForgetResult(val removed: Int, val entitiesRemoved: List<String>, val warning: String? = null)

object MemoryWarning {
    fun from(answer: JSONObject): String? = (answer.opt("warning") as? String)?.trim()?.takeIf { it.isNotEmpty() }

    fun shown(done: String, warning: String?): String = listOfNotNull(done, warning?.trim()?.takeIf { it.isNotEmpty() }).joinToString(" ")
}

object ChatIds {
    private const val MAX_CHARS = 100
    private val PLAIN = Regex("""[A-Za-z0-9_-]+""")

    fun plain(conversationId: String): String? =
        conversationId.takeIf { it.length <= MAX_CHARS && PLAIN.matches(it) }
}

sealed interface RatingOutcome {
    data class Saved(val id: Long?) : RatingOutcome
    data object Refused : RatingOutcome
}

object Ratings {
    const val UP = "up"
    const val DOWN = "down"
    const val MAX_REASON_CHARS = 500
    const val REFUSED = "Arty can't keep a rating for this reply."
    const val REASON_KEPT = "Thanks, Arty kept your reason"
    private val ARTY_IDS = setOf("auto", MainModel.ID)
    private val NOT_ARTY_PREFIXES = listOf("solo/", "remote/", "arty/remote/")
    private const val ARTY_PREFIX = "arty/"

    fun usesArtyBrain(modelId: String): Boolean {
        if (modelId.isBlank()) return false
        if (NOT_ARTY_PREFIXES.any { modelId.startsWith(it) }) return false
        return modelId in ARTY_IDS || modelId.startsWith(ARTY_PREFIX)
    }

    fun reasonQuestion(rating: String): String =
        if (rating == UP) "What was good about it? (optional)" else "What was wrong with it? (optional)"

    private fun isPrivate(models: List<ModelOption>, identifier: String?): Boolean =
        identifier != null && models.any { it.private && (it.id == identifier || it.model == identifier) }

    fun canRate(
        role: String, content: String, failed: Boolean, refused: Boolean,
        conversationModel: String, replyModel: String?, models: List<ModelOption>, modelsKnown: Boolean,
    ): Boolean {
        if (!modelsKnown) return false
        if (role != "assistant" || failed || refused || content.isBlank()) return false
        if (!usesArtyBrain(conversationModel)) return false
        return !isPrivate(models, conversationModel) && !isPrivate(models, replyModel)
    }

    fun isQuietRefusal(error: ArtyException): Boolean = error.fromBrain && !error.accessLapsed && (error.status == 403 || error.status == 404)
}

class LearnedFeed(private val fetch: (offset: Int) -> LearnedPage) {
    var facts: List<LearnedFact> = emptyList()
        private set
    var next: Int? = null
        private set
    var failed = false
        private set

    fun reload(): ArtyException? = load(0, replace = true)

    fun more(): ArtyException? {
        val offset = next ?: return null
        return load(offset, replace = false)
    }

    private fun load(offset: Int, replace: Boolean): ArtyException? {
        val page = try {
            fetch(offset)
        } catch (error: ArtyException) {
            failed = true
            return error
        }
        failed = false
        facts = ((if (replace) emptyList() else facts) + page.facts).distinctBy { it.entity to it.fact }
        next = page.nextOffset.takeIf { page.facts.isNotEmpty() }
        return null
    }
}

object MemoryKeys {
    const val LEARNED_HEAD = "learned-head"
    const val LEARNED_EMPTY = "learned-empty"
    const val LEARNED_FAILED = "learned-failed"
    const val LEARNED_MORE = "learned-more"
    const val LEARNED_END = "learned-end"

    fun entity(name: String): String = "entity:$name"

    fun fact(fact: LearnedFact): String = "fact:${fact.entity}:${fact.fact}"
}

class NoticeGate(private val clockMs: () -> Long = System::currentTimeMillis) {
    private var lastText: String? = null
    private var lastAtMs = 0L

    fun allow(text: String): Boolean {
        val now = clockMs()
        if (text == lastText && now - lastAtMs < REPEAT_AFTER_MS) return false
        lastText = text
        lastAtMs = now
        return true
    }

    fun reset() {
        lastText = null
    }

    companion object {
        const val REPEAT_AFTER_MS = 5 * 60 * 1000L
    }
}

class WaitCheck {
    private var token = 0
    private var chatId: String? = null
    private var jobSpoke = false

    fun begin(conversationId: String): Int {
        chatId = conversationId
        jobSpoke = false
        return ++token
    }

    fun jobSpoke() {
        jobSpoke = true
    }

    fun cancel() {
        token++
        chatId = null
    }

    fun shouldApply(ticket: Int, currentConversationId: String): Boolean =
        ticket == token && chatId == currentConversationId && !jobSpoke
}
