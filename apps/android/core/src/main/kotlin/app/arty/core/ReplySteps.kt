package app.arty.core

import org.json.JSONArray
import org.json.JSONObject
import java.net.URI
import java.net.URISyntaxException
import kotlin.math.roundToLong

data class StepPage(val title: String, val site: String, val url: String? = null)

enum class StepState(val wire: String) { RUNNING("running"), DONE("done"), FAILED("failed"), WAITING("waiting") }

data class ReplyStep(
    val id: Long,
    val kind: String,
    val label: String,
    val state: StepState,
    val ms: Long? = null,
    val detail: String = "",
    val pages: List<StepPage> = emptyList(),
    val results: Int? = null,
    val opens: Boolean = false,
)

data class Timeline(val steps: List<ReplyStep>, val ms: Long)

data class WorkingLine(val id: Long?, val label: String, val since: Long)

data class StepRow(
    val key: String,
    val state: StepState,
    val label: String,
    val detail: String = "",
    val note: String = "",
    val pages: List<StepPage> = emptyList(),
    val step: ReplyStep? = null,
    val hasDetails: Boolean = false,
) {
    val opens: Boolean get() = hasDetails || pages.isNotEmpty()
}

object ReplySteps {
    private const val MAX_STEPS = 60
    private const val MAX_PAGES = 8
    private const val LABEL_CHARS = 80
    private const val DETAIL_CHARS = 120
    private const val SENTENCE_CHARS = 200
    private const val URL_CHARS = 500
    private const val MAX_STORED_CHARS = 12_000
    private const val MS_PER_SECOND = 1_000L
    private const val SECONDS_PER_MINUTE = 60L
    private const val SEARCH_KIND = "search"
    private const val THINKING_KIND = "thinking"
    private const val PLAIN_LABEL = "Thinking"
    private const val UNKNOWN_KIND_LABEL = "Step"
    private const val LABEL_STAYS_MS = 700L
    private val KIND_LABELS = mapOf(
        "thinking" to "Thinking", "search" to "Search", "read" to "Reading", "calendar" to "Calendar", "mail" to "Mail",
        "memory" to "Memory", "file" to "File", "computer" to "Computer", "code" to "Code", "home" to "Home server",
        "job" to "Reminders and jobs", "check" to "Check", "writing" to "Writing",
    )
    private val QUIET_KINDS = setOf(THINKING_KIND, "check", "writing", "other")
    private val COUNTED = listOf(
        "Read a page" to "Read # pages", "Read a file" to "Read # files", "Checked a website" to "Checked # websites",
        "Checked a price" to "Checked # prices", "Ran a command" to "Ran # commands", "Worked on an email" to "Worked on # emails",
        "Worked on a home device" to "Worked on # home devices", "Used a tool" to "Used # tools",
    ).map { (one, many) -> CountedLabel(one, many) }
    private val WEB_SCHEMES = setOf("http", "https")
    private val SPACES = Regex(" {2,}")
    private val UNSEEN_TYPES = setOf(
        Character.CONTROL, Character.FORMAT, Character.PRIVATE_USE, Character.SURROGATE,
        Character.LINE_SEPARATOR, Character.PARAGRAPH_SEPARATOR, Character.SPACE_SEPARATOR,
    ).map { it.toInt() }.toSet()
    private val BLANK_LOOKING = listOf(
        0x034F..0x034F, 0x115F..0x1160, 0x17B4..0x17B5, 0x180B..0x180F, 0x2065..0x2065, 0x2800..0x2800,
        0x3164..0x3164, 0xFE00..0xFE0F, 0xFFA0..0xFFA0, 0xFFF0..0xFFF8, 0xE0000..0xE0FFF,
    )

    fun read(json: JSONObject?): Timeline? {
        val steps = json?.optJSONArray("steps") ?: return null
        val numbered = (0 until minOf(steps.length(), MAX_STEPS)).mapNotNull { index ->
            steps.optJSONObject(index)?.let { step -> readStep(step, index)?.let { (wholeNumber(step.opt("id")) ?: Long.MAX_VALUE) to it } }
        }
        val kept = numbered.sortedBy { (id, _) -> id }.map { (_, step) -> step }
        return Timeline(kept, wholeNumber(json.opt("ms")) ?: 0L)
    }

    private fun readStep(step: JSONObject, index: Int): ReplyStep? {
        val label = plainText(step.opt("label"), LABEL_CHARS).ifEmpty { labelOfAnEmptiedStep(step) }
        if (label.isEmpty()) return null
        val pages = step.optJSONArray("pages")
        return ReplyStep(
            id = wholeNumber(step.opt("id")) ?: index.toLong(),
            kind = plainText(step.opt("kind"), LABEL_CHARS),
            label = label,
            state = stateOf(step),
            ms = wholeNumber(step.opt("ms")),
            detail = plainText(step.opt("detail"), DETAIL_CHARS),
            pages = (0 until minOf(pages?.length() ?: 0, MAX_PAGES)).mapNotNull { pages?.optJSONObject(it)?.let(::readPage) },
            results = wholeNumber(step.opt("results"))?.coerceAtMost(Int.MAX_VALUE.toLong())?.toInt(),
            opens = step.opt("opens") == true && wholeNumber(step.opt("id")) != null,
        )
    }

    internal fun stateOf(step: JSONObject): StepState = StepState.entries.firstOrNull { it.wire == step.opt("state") } ?: StepState.DONE

    internal fun sentence(value: Any?): String = plainText(value, SENTENCE_CHARS)

    private fun labelOfAnEmptiedStep(step: JSONObject): String {
        val lostItsWords = step.isNull("label") || step.opt("label") == ""
        val kind = step.opt("kind") as? String
        return if (lostItsWords && kind != null && step.has("state")) plainWordFor(kind) else ""
    }

    private fun plainWordFor(kind: String): String = KIND_LABELS[kind] ?: UNKNOWN_KIND_LABEL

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
        val shown = if (tidy.codePointCount(0, tidy.length) <= most) tidy else tidy.substring(0, tidy.offsetByCodePoints(0, most))
        return if (shown.codePoints().allMatch(::looksBlank)) "" else shown
    }

    private fun isUnseen(codePoint: Int): Boolean = Character.getType(codePoint) in UNSEEN_TYPES

    private fun looksBlank(codePoint: Int): Boolean = codePoint == ' '.code || BLANK_LOOKING.any { codePoint in it }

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
            if (step.opens) json.put("opens", true)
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

    fun waitsForAnOk(timeline: Timeline?): Boolean = timeline?.steps.orEmpty().any { it.state == StepState.WAITING }

    fun durationLabel(ms: Long): String {
        val seconds = maxOf(1L, (ms.toDouble() / MS_PER_SECOND).roundToLong())
        if (seconds < SECONDS_PER_MINUTE) return "${seconds}s"
        return "${seconds / SECONDS_PER_MINUTE}m ${seconds % SECONDS_PER_MINUTE}s"
    }

    fun thoughtLine(timeline: Timeline): String = "Thought for ${durationLabel(timeline.ms)}"

    fun summary(timeline: Timeline): String {
        val did = timeline.steps.filter { it.opens || it.kind !in QUIET_KINDS }.map { it.label }
        val said = LinkedHashMap<Any, Int>()
        did.forEach { label ->
            val counted = COUNTED.firstNotNullOfOrNull { kind -> kind.countIn(label)?.let { kind to it } }
            said.merge(counted?.first ?: label, counted?.second ?: 0, Int::plus)
        }
        val phrases = said.map { (words, count) -> if (words is CountedLabel) words.say(count) else words.toString() }
        return phrases.mapIndexed { index, phrase -> if (index == 0) phrase else phrase.replaceFirstChar { it.lowercaseChar() } }
            .joinToString(", ").ifEmpty { thoughtLine(timeline) }
    }

    fun plainLine(now: Long): WorkingLine = WorkingLine(null, PLAIN_LABEL, now)

    fun openingLine(timeline: Timeline?, now: Long): WorkingLine =
        stepGoingOn(timeline?.steps.orEmpty())?.let { WorkingLine(it.id, it.label, now) } ?: plainLine(now)

    fun nextLine(line: WorkingLine, timeline: Timeline?, now: Long): WorkingLine {
        val steps = timeline?.steps.orEmpty()
        val next = openingLine(timeline, now)
        return when {
            next.label == line.label -> line.copy(id = next.id)
            staysFor(line, now) > 0 && mayStillBeShown(line, steps) -> line
            else -> next
        }
    }

    fun staysFor(line: WorkingLine, now: Long): Long = maxOf(0L, line.since + LABEL_STAYS_MS - now)

    private fun stepGoingOn(steps: List<ReplyStep>): ReplyStep? = steps.withIndex().lastOrNull { (index, step) ->
        step.state == StepState.RUNNING || step.state == StepState.WAITING && index == steps.lastIndex
    }?.value

    private fun mayStillBeShown(line: WorkingLine, steps: List<ReplyStep>): Boolean =
        line.id == null || steps.any { it.id == line.id && (it.label == line.label || it.label != plainWordFor(it.kind)) }

    fun countedFrom(since: Long, now: Long, timeline: Timeline): Long = minOf(since, now - timeline.ms)

    fun rows(timeline: Timeline, isRunning: Boolean, canOpen: Boolean = false, sentences: Map<Long, String> = emptyMap()): List<StepRow> {
        val last = timeline.steps.lastOrNull()
        val saysTheLineAgain = isRunning && last?.kind == THINKING_KIND && last.state == StepState.RUNNING
        val shown = if (saysTheLineAgain) timeline.steps.dropLast(1) else timeline.steps
        return withOwnKeys(shown.map { rowFor(it, canOpen, sentences) })
    }

    private fun withOwnKeys(rows: List<StepRow>): List<StepRow> {
        val timesSeen = mutableMapOf<String, Int>()
        return rows.map { row ->
            val times = (timesSeen[row.key] ?: 0) + 1
            timesSeen[row.key] = times
            if (times == 1) row else row.copy(key = "${row.key}-$times")
        }
    }

    private fun rowFor(step: ReplyStep, canOpen: Boolean, sentences: Map<Long, String>): StepRow {
        val note = listOfNotNull(
            step.results?.takeIf { step.kind == SEARCH_KIND }?.let(::resultsLabel),
            step.ms?.takeIf { it >= MS_PER_SECOND }?.let(::durationLabel),
        ).joinToString(" · ")
        val fuller = sentences[step.id]?.takeIf { step.opens && step.state == StepState.DONE && it != step.label }
        return StepRow("step-${step.id}", step.state, fuller ?: step.label, if (fuller == null) step.detail else "", note, step.pages, step,
            hasDetails = step.opens && canOpen)
    }

    private fun resultsLabel(count: Int): String = when (count) {
        0 -> "No results"
        1 -> "1 result"
        else -> "$count results"
    }
}

private class CountedLabel(private val one: String, private val many: String) {
    private val pattern = Regex(Regex.escape(many).replace("#", "\\E(\\d{1,4})\\Q"))

    fun countIn(label: String): Int? = if (label == one) 1 else pattern.matchEntire(label)?.groupValues?.get(1)?.toInt()

    fun say(count: Int): String = if (count == 1) one else many.replace("#", "$count")
}
