package app.arty.core

import org.json.JSONArray
import org.json.JSONObject
import java.net.URI
import java.net.URISyntaxException
import kotlin.math.roundToLong

data class StepPage(val title: String, val site: String, val url: String? = null)

enum class StepState(val wire: String) { RUNNING("running"), DONE("done"), FAILED("failed"), WAITING("waiting"), LIVE("live") }

data class ReplyStep(
    val id: Long,
    val kind: String,
    val label: String,
    val state: StepState,
    val ms: Long? = null,
    val detail: String = "",
    val pages: List<StepPage> = emptyList(),
    val results: Int? = null,
)

data class Timeline(val steps: List<ReplyStep>, val ms: Long)

data class StepRow(
    val key: String,
    val isSearch: Boolean,
    val state: StepState,
    val label: String,
    val detail: String = "",
    val note: String = "",
    val pages: List<StepPage> = emptyList(),
)

sealed interface OpenSteps {
    data object Running : OpenSteps
    data class Reply(val time: Long) : OpenSteps
}

object ReplySteps {
    private const val MAX_STEPS = 60
    private const val MAX_PAGES = 8
    private const val LABEL_CHARS = 80
    private const val DETAIL_CHARS = 120
    private const val URL_CHARS = 500
    private const val MAX_STORED_CHARS = 12_000
    private const val MS_PER_SECOND = 1_000L
    private const val SECONDS_PER_MINUTE = 60L
    private const val SEARCH_KIND = "search"
    private const val THINKING_KIND = "thinking"
    private const val LIVE_KEY = "live"
    private const val LIVE_LABEL = "Thinking"
    private val WEB_SCHEMES = setOf("http", "https")
    private val SPACES = Regex(" {2,}")
    private val UNSEEN_TYPES = setOf(
        Character.CONTROL, Character.FORMAT, Character.PRIVATE_USE, Character.SURROGATE,
        Character.LINE_SEPARATOR, Character.PARAGRAPH_SEPARATOR, Character.SPACE_SEPARATOR,
    ).map { it.toInt() }.toSet()

    fun read(json: JSONObject?): Timeline? {
        val steps = json?.optJSONArray("steps") ?: return null
        val kept = (0 until minOf(steps.length(), MAX_STEPS)).mapNotNull { index -> steps.optJSONObject(index)?.let { readStep(it, index) } }
        return Timeline(kept, wholeNumber(json.opt("ms")) ?: 0L)
    }

    private fun readStep(step: JSONObject, index: Int): ReplyStep? {
        val label = plainText(step.opt("label"), LABEL_CHARS)
        if (label.isEmpty()) return null
        val pages = step.optJSONArray("pages")
        return ReplyStep(
            id = wholeNumber(step.opt("id")) ?: index.toLong(),
            kind = plainText(step.opt("kind"), LABEL_CHARS),
            label = label,
            state = StepState.entries.firstOrNull { it != StepState.LIVE && it.wire == step.opt("state") } ?: StepState.DONE,
            ms = wholeNumber(step.opt("ms")),
            detail = plainText(step.opt("detail"), DETAIL_CHARS),
            pages = (0 until minOf(pages?.length() ?: 0, MAX_PAGES)).mapNotNull { pages?.optJSONObject(it)?.let(::readPage) },
            results = wholeNumber(step.opt("results"))?.coerceAtMost(Int.MAX_VALUE.toLong())?.toInt(),
        )
    }

    private fun readPage(page: JSONObject): StepPage? {
        val site = plainText(page.opt("site"), LABEL_CHARS)
        val title = plainText(page.opt("title"), LABEL_CHARS).ifEmpty { site }
        return if (title.isEmpty()) null else StepPage(title, site, pageAddress(page.opt("url") as? String))
    }

    private fun plainText(value: Any?, most: Int): String {
        if (value !is String) return ""
        val seen = StringBuilder()
        value.codePoints().forEach { seen.appendCodePoint(if (isUnseen(it)) ' '.code else it) }
        val tidy = seen.toString().replace(SPACES, " ").trim()
        return if (tidy.codePointCount(0, tidy.length) <= most) tidy else tidy.substring(0, tidy.offsetByCodePoints(0, most))
    }

    private fun isUnseen(codePoint: Int): Boolean = Character.getType(codePoint) in UNSEEN_TYPES

    private fun wholeNumber(value: Any?): Long? =
        (value as? Number)?.toDouble()?.takeIf { it.isFinite() && it >= 0 }?.roundToLong()

    fun pageAddress(value: String?): String? {
        if (value == null || value.length > URL_CHARS) return null
        if (value.any { it.isWhitespace() || isUnseen(it.code) && !it.isSurrogate() }) return null
        val uri = try {
            URI(value)
        } catch (error: URISyntaxException) {
            return null
        }
        val hostAndPort = uri.rawAuthority.orEmpty().substringAfterLast('@')
        val hasHost = hostAndPort.isNotEmpty() && !hostAndPort.startsWith(':')
        val isWeb = uri.scheme?.lowercase() in WEB_SCHEMES && hasHost
        return value.takeIf { isWeb }
    }

    fun toJson(timeline: Timeline): JSONObject {
        val steps = JSONArray()
        timeline.steps.forEach { step ->
            val json = JSONObject().put("id", step.id).put("kind", step.kind).put("label", step.label).put("state", step.state.wire)
            step.ms?.let { json.put("ms", it) }
            if (step.detail.isNotEmpty()) json.put("detail", step.detail)
            step.results?.let { json.put("results", it) }
            if (step.pages.isNotEmpty()) json.put("pages", JSONArray(step.pages.map(::pageJson)))
            steps.put(json)
        }
        return JSONObject().put("steps", steps).put("ms", timeline.ms)
    }

    private fun pageJson(page: StepPage): JSONObject {
        val json = JSONObject().put("title", page.title).put("site", page.site)
        page.url?.let { json.put("url", it) }
        return json
    }

    fun stored(timeline: Timeline?): Timeline? {
        if (timeline == null || timeline.steps.isEmpty()) return null
        val excess = toJson(timeline).toString().length - MAX_STORED_CHARS
        return if (excess <= 0) timeline else withoutOldestPages(timeline, excess)
    }

    private fun withoutOldestPages(timeline: Timeline, excess: Int): Timeline {
        var stillOver = excess
        val steps = timeline.steps.map { step ->
            var dropped = 0
            while (stillOver > 0 && dropped < step.pages.size) {
                stillOver -= pageJson(step.pages[dropped]).toString().length + 1
                dropped++
            }
            step.copy(pages = step.pages.drop(dropped))
        }
        return timeline.copy(steps = steps)
    }

    fun durationLabel(ms: Long): String {
        val seconds = maxOf(1L, (ms.toDouble() / MS_PER_SECOND).roundToLong())
        if (seconds < SECONDS_PER_MINUTE) return "${seconds}s"
        return "${seconds / SECONDS_PER_MINUTE}m ${seconds % SECONDS_PER_MINUTE}s"
    }

    fun thoughtLine(timeline: Timeline): String = "Thought for ${durationLabel(timeline.ms)}"

    fun thinkingLine(elapsedSeconds: Long): String = "Thinking... ${elapsedSeconds}s"

    fun countedFrom(since: Long, now: Long, timeline: Timeline): Long = minOf(since, now - timeline.ms)

    fun rows(timeline: Timeline, isRunning: Boolean): List<StepRow> {
        if (!isRunning) return rowsWithOwnKeys(timeline.steps)
        val last = timeline.steps.lastOrNull()
        val lastIsTheThinking = last?.kind == THINKING_KIND && last.state == StepState.RUNNING
        val shown = if (lastIsTheThinking) timeline.steps.dropLast(1) else timeline.steps
        return rowsWithOwnKeys(shown) + StepRow(LIVE_KEY, isSearch = false, StepState.LIVE, LIVE_LABEL)
    }

    private fun rowsWithOwnKeys(steps: List<ReplyStep>): List<StepRow> {
        val timesSeen = mutableMapOf<String, Int>()
        return steps.map(::rowFor).map { row ->
            val times = (timesSeen[row.key] ?: 0) + 1
            timesSeen[row.key] = times
            if (times == 1) row else row.copy(key = "${row.key}-$times")
        }
    }

    private fun rowFor(step: ReplyStep): StepRow {
        val isSearch = step.kind == SEARCH_KIND
        val note = listOfNotNull(
            step.results?.takeIf { isSearch }?.let(::resultsLabel),
            step.ms?.takeIf { it >= MS_PER_SECOND }?.let(::durationLabel),
        ).joinToString(" · ")
        return StepRow("step-${step.id}", isSearch, step.state, step.label, step.detail, note, step.pages)
    }

    private fun resultsLabel(count: Int): String = when (count) {
        0 -> "No results"
        1 -> "1 result"
        else -> "$count results"
    }

    fun settle(open: OpenSteps?, replyTime: Long, timeline: Timeline?): OpenSteps? {
        if (open != OpenSteps.Running) return open
        return timeline?.let { OpenSteps.Reply(replyTime) }
    }
}
