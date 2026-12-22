package app.arty.core

import org.json.JSONArray
import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ReplyStepsTest {
    private fun timeline(vararg steps: JSONObject, ms: Long = 1_000) =
        ReplySteps.read(JSONObject().put("steps", JSONArray(steps.toList())).put("ms", ms))!!

    private fun step(label: String = "Worked it out", id: Int = 1, kind: String = "other", state: String = "done") =
        JSONObject().put("id", id).put("kind", kind).put("label", label).put("state", state)

    private fun page(title: String, url: String) = JSONObject().put("site", "sea.example").put("title", title).put("url", url)

    @Test
    fun `reads a step with everything the brain sends`() {
        val search = step("Searched the web", id = 3, kind = "search").put("ms", 1_200).put("detail", "tallest lighthouse")
            .put("results", 2).put("pages", JSONArray(listOf(page("All lighthouses", "https://sea.example/list")))).put("later", true)
        val read = timeline(search, ms = 12_300)
        assertEquals(12_300L, read.ms)
        assertEquals(
            ReplyStep(3, "search", "Searched the web", StepState.DONE, 1_200, "tallest lighthouse",
                listOf(StepPage("All lighthouses", "sea.example", "https://sea.example/list")), 2),
            read.steps.single(),
        )
    }

    @Test
    fun `nothing is made up when there is no list or a step has no label`() {
        assertNull(ReplySteps.read(null))
        assertNull(ReplySteps.read(JSONObject().put("ms", 5)))
        val read = timeline(JSONObject().put("id", 1).put("kind", "search"), step("  ", id = 2), JSONObject().put("label", 42), ms = -1)
        assertEquals(emptyList(), read.steps)
        assertEquals(0L, read.ms)
    }

    @Test
    fun `odd characters become single spaces and long text is cut`() {
        val dirty = "Read\u0000 a\u202e page\n\n\u2028\u200bnow\t"
        val read = timeline(step(dirty).put("detail", "d".repeat(500)), step("\uD83D\uDE00".repeat(100), id = 2))
        assertEquals("Read a page now", read.steps[0].label)
        assertEquals(120, read.steps[0].detail.length)
        assertEquals("\uD83D\uDE00".repeat(80), read.steps[1].label)
    }

    @Test
    fun `at most sixty steps and eight pages are kept`() {
        val pages = JSONArray((1..20).map { page("Page $it", "https://sea.example/$it") })
        val read = timeline(*(1..90).map { step(id = it).put("pages", pages) }.toTypedArray())
        assertEquals(60, read.steps.size)
        assertEquals(8, read.steps.first().pages.size)
    }

    @Test
    fun `only web addresses can be opened`() {
        assertEquals("https://sea.example/a?b=1", ReplySteps.pageAddress("https://sea.example/a?b=1"))
        assertEquals("HTTP://sea.example", ReplySteps.pageAddress("HTTP://sea.example"))
        listOf("javascript:alert(1)", "file:///etc/passwd", "intent://x", "content://x", "https://", "https://sea.example/a b",
            "https://sea.example/\u202e", "sea.example", "https://sea.example/" + "a".repeat(600), "", null).forEach {
            assertNull(ReplySteps.pageAddress(it), "$it")
        }
        val read = timeline(step().put("pages", JSONArray(listOf(page("Bad", "javascript:alert(1)"), JSONObject().put("url", "https://x.example")))))
        assertEquals(listOf(StepPage("Bad", "sea.example", null)), read.steps.single().pages)
    }

    @Test
    fun `an unknown kind or state is taken calmly`() {
        val read = timeline(step(kind = "teleport", state = "exploded"))
        assertEquals("teleport", read.steps.single().kind)
        assertEquals(StepState.DONE, read.steps.single().state)
    }

    @Test
    fun `durations read the way the other apps say them`() {
        assertEquals("1s", ReplySteps.durationLabel(0))
        assertEquals("12s", ReplySteps.durationLabel(12_300))
        assertEquals("1m 15s", ReplySteps.durationLabel(75_000))
        assertEquals("Thought for 12s", ReplySteps.thoughtLine(Timeline(emptyList(), 12_000)))
        assertEquals("Thinking... 9s", ReplySteps.thinkingLine(9))
    }

    @Test
    fun `coming back counts on from the brain's time and never backwards`() {
        assertEquals(90_000L, ReplySteps.countedFrom(100_000, 100_000, Timeline(emptyList(), 10_000)))
        assertEquals(50_000L, ReplySteps.countedFrom(50_000, 100_000, Timeline(emptyList(), 10_000)))
    }

    @Test
    fun `finished rows carry results for a search and a time of a second or more`() {
        val read = timeline(
            step("Searched the web", id = 1, kind = "search").put("results", 0).put("ms", 2_000),
            step("Read a page", id = 2, kind = "read").put("results", 3).put("ms", 400),
            step("Searched the web", id = 3, kind = "search").put("results", 1),
        )
        val rows = ReplySteps.rows(read, isRunning = false)
        assertEquals(listOf("No results · 2s", "", "1 result"), rows.map { it.note })
        assertEquals(listOf(true, false, true), rows.map { it.isSearch })
        assertEquals(listOf("step-1", "step-2", "step-3"), rows.map { it.key })
    }

    @Test
    fun `a running list ends with Thinking and does not say it twice`() {
        val thinking = step("Thinking", id = 2, kind = "thinking", state = "running")
        val rows = ReplySteps.rows(timeline(step("Searched the web"), thinking), isRunning = true)
        assertEquals(listOf("Searched the web", "Thinking"), rows.map { it.label })
        assertEquals(StepState.LIVE, rows.last().state)
        val searching = ReplySteps.rows(timeline(step("Searching the web", state = "running")), isRunning = true)
        assertEquals(listOf("Searching the web", "Thinking"), searching.map { it.label })
        assertTrue(ReplySteps.rows(timeline(thinking), isRunning = false).single().state == StepState.RUNNING)
    }

    @Test
    fun `a kept timeline reads back the same and drops pages when it is too big`() {
        val read = timeline(step().put("ms", 5).put("results", 1).put("detail", "x")
            .put("pages", JSONArray(listOf(page("A", "https://sea.example/a")))))
        assertEquals(read, ReplySteps.stored(read))
        assertEquals(read, ReplySteps.read(ReplySteps.toJson(read)))
        val long = "https://sea.example/" + "a".repeat(400)
        val pages = JSONArray((1..8).map { page("Page $it", long + it) })
        val big = timeline(*(1..10).map { step(id = it).put("pages", pages) }.toTypedArray())
        val kept = ReplySteps.stored(big)!!
        assertEquals(10, kept.steps.size)
        assertTrue(kept.steps.first().pages.isEmpty())
        assertNull(ReplySteps.stored(Timeline(emptyList(), 5)))
        assertNull(ReplySteps.stored(null))
    }

    @Test
    fun `an open running sheet follows the finished reply or closes when it has no steps`() {
        val steps = timeline(step())
        assertEquals(OpenSteps.Reply(7), ReplySteps.settle(OpenSteps.Running, 7, steps))
        assertNull(ReplySteps.settle(OpenSteps.Running, 7, null))
        assertEquals(OpenSteps.Reply(3), ReplySteps.settle(OpenSteps.Reply(3), 7, steps))
        assertNull(ReplySteps.settle(null, 7, steps))
    }

    @Test
    fun `tools are still named under a reply that has steps`() {
        val tools = listOf("research__web_search", "read_web_page", "read_web_page", ToolChips.CONFIDENCE_HELD, "schedule_task")
        assertEquals("used web search · read web page · schedule task", ToolChips.usedLine(tools))
        assertNull(ToolChips.usedLine(listOf(ToolChips.CONFIDENCE_HELD)))
        assertNull(ToolChips.usedLine(emptyList()))
    }

    @Test
    fun `row keys stay unique whatever ids the brain sends`() {
        val noId = JSONObject().put("label", "No id")
        val rows = ReplySteps.rows(timeline(step(id = 1), step(id = 1), noId, step(id = 2), step(id = 1)), isRunning = true)
        assertEquals(rows.size, rows.map { it.key }.toSet().size)
    }

    @Test
    fun `the oldest pages go first until a long search history fits`() {
        val long = "https://sea.example/" + "a".repeat(150)
        fun pagesOf(search: Int) = JSONArray((1..8).map { page("Page $it", "$long/$search/$it") })
        val read = timeline(*(1..7).map { step("Searched the web", id = it, kind = "search").put("pages", pagesOf(it)) }.toTypedArray())
        val kept = ReplySteps.stored(read)!!
        val newestFirst = read.steps.flatMap { it.pages }.asReversed()
        val keptNewestFirst = kept.steps.flatMap { it.pages }.asReversed()
        assertEquals(read.steps.map { it.copy(pages = emptyList()) }, kept.steps.map { it.copy(pages = emptyList()) })
        assertTrue(ReplySteps.toJson(kept).toString().length <= 12_000)
        assertTrue(keptNewestFirst.size >= 30, "kept ${keptNewestFirst.size}")
        assertEquals(newestFirst.take(keptNewestFirst.size), keptNewestFirst)
        assertEquals(kept, ReplySteps.stored(kept))
    }

    @Test
    fun `an address without a host is not opened`() {
        listOf("https:///list", "https:/list", "https:list", "https://:80/list", "https://someone@/list").forEach {
            assertNull(ReplySteps.pageAddress(it), it)
        }
        assertEquals("https://someone@sea.example:80/list", ReplySteps.pageAddress("https://someone@sea.example:80/list"))
        assertEquals("https://a_b.example", ReplySteps.pageAddress("https://a_b.example"))
    }

    @Test
    fun `an endless number is not taken as a time or a count`() {
        val read = ReplySteps.read(JSONObject("""{"ms":1e999,"steps":[{"id":1e999,"label":"One","ms":1e999,"results":1e999}]}"""))!!
        assertEquals(0L, read.ms)
        assertEquals(ReplyStep(0, "", "One", StepState.DONE), read.steps.single())
    }

    @Test
    fun `a last thinking step that is finished stays in a running list`() {
        val rows = ReplySteps.rows(timeline(step("Thought it through", kind = "thinking")), isRunning = true)
        assertEquals(listOf("Thought it through", "Thinking"), rows.map { it.label })
    }
}
