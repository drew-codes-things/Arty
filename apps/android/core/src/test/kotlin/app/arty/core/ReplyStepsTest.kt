package app.arty.core

import org.json.JSONArray
import org.json.JSONObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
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
    fun `a label nobody can see counts as no label`() {
        for (label in listOf("\u200b\u200b", "\u202e\u2066", "\u200f", "\u3164", "\u115f\u1160", "\u2800 \u2800", "\u034f", "\ufe0f", "\udb40\udd00")) {
            assertEquals(emptyList(), timeline(step(label)).steps, label.map { it.code }.toString())
        }
        assertEquals("\u2764\ufe0f", timeline(step("\u2764\ufe0f")).steps.single().label)
    }

    @Test
    fun `steps out of order are shown in the order of their ids, those without one last`() {
        val noId = JSONObject().put("kind", "other").put("label", "No id").put("state", "done")
        val read = timeline(noId, step("Third", 3), step("First", 1), step("Second", 2))
        assertEquals(listOf("First", "Second", "Third", "No id"), read.steps.map { it.label })
    }

    @Test
    fun `a step that goes on under a new id with the same words is the one the line follows`() {
        val first = ReplySteps.nextLine(ReplySteps.plainLine(0), timeline(going("Searching the web", 1)), 1_000)
        val done = step("Searching the web", 1, "search")
        val renewed = ReplySteps.nextLine(first, timeline(done, going("Searching the web", 2)), 1_100)
        val emptied = JSONObject().put("id", 2).put("kind", "search").put("state", "done")
        assertEquals("Reading a page", ReplySteps.nextLine(renewed, timeline(done, emptied, going("Reading a page", 3)), 1_200).label)
    }

    @Test
    fun `a line that is shown anew says the step going on at once`() {
        assertEquals("Reading a page", ReplySteps.openingLine(timeline(going("Reading a page", 1)), 5_000).label)
        assertEquals("Thinking", ReplySteps.openingLine(timeline(step("Searched the web")), 5_000).label)
        assertEquals("Thinking", ReplySteps.openingLine(null, 5_000).label)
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
    }

    @Test
    fun `a reply waits for an OK when one of its steps does`() {
        assertTrue(ReplySteps.waitsForAnOk(timeline(step("Searched the web"), step("Waiting for your OK", id = 2, state = "waiting"))))
        assertTrue(ReplySteps.waitsForAnOk(timeline(step("Waiting for your OK", state = "waiting"), step("Checked", id = 2))))
        assertFalse(ReplySteps.waitsForAnOk(timeline(step("Searched the web"), step("Reading a page", id = 2, state = "running"))))
        assertFalse(ReplySteps.waitsForAnOk(null))
    }

    private fun going(label: String, id: Int, state: String = "running") = step(label, id, "search", state)

    private fun labelOf(vararg steps: JSONObject) = ReplySteps.nextLine(ReplySteps.plainLine(0), timeline(*steps), 10_000).label

    @Test
    fun `the line says the newest step that is going on, and Thinking when none is`() {
        assertEquals("Thinking", ReplySteps.nextLine(ReplySteps.plainLine(0), null, 10_000).label)
        assertEquals("Thinking", labelOf(step("Searched the web")))
        assertEquals("Reading a page", labelOf(going("Searching the web", 1), going("Reading a page", 2), step("Checked", id = 3)))
        assertEquals("Searching the web", labelOf(going("Searching the web", 1).put("detail", "tallest lighthouse")))
        assertEquals("Waiting for your OK", labelOf(going("Reading a page", 1), going("Waiting for your OK", 2, "waiting")))
        assertEquals("Thinking", labelOf(going("Waiting for your OK", 1, "waiting"), step("Wrote the answer", id = 2)))
    }

    @Test
    fun `a label stays for 0,7 seconds before the newest one takes its place`() {
        val first = ReplySteps.nextLine(ReplySteps.plainLine(0), timeline(going("Searching the web", 1)), 1_000)
        val news = timeline(step("Searched the web", id = 1, kind = "search"), going("Reading a page", 2))
        assertEquals(first, ReplySteps.nextLine(first, news, 1_699))
        assertEquals(1L, ReplySteps.staysFor(first, 1_699))
        assertEquals("Reading a page", ReplySteps.nextLine(first, news, 1_700).label)
        val thinking = ReplySteps.nextLine(ReplySteps.plainLine(1_000), timeline(step("Thinking", 1, "thinking", "running")), 1_050)
        val after = timeline(step("Thinking", 1, "thinking", "running"), going("Reading a page", 2))
        assertEquals("Thinking", ReplySteps.nextLine(thinking, after, 1_100).label)
    }

    @Test
    fun `a step that lost its words is the plain word for its kind, at once`() {
        fun emptied(kind: String) = JSONObject().put("id", 1).put("kind", kind).put("state", "running").put("ms", JSONObject.NULL)
        assertEquals(listOf("Search", "Step"), listOf("search", "teleport").map { timeline(emptied(it)).steps.single().label })
        val first = ReplySteps.nextLine(ReplySteps.plainLine(0), timeline(going("Searching the web", 1)), 1_000)
        assertEquals("Search", ReplySteps.nextLine(first, timeline(emptied("search")), 1_001).label)
        assertEquals("Reading a page", ReplySteps.nextLine(first, timeline(emptied("search").put("state", "done"), going("Reading a page", 2)), 1_001).label)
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
        assertEquals(listOf("step-1", "step-2", "step-3"), rows.map { it.key })
    }

    @Test
    fun `a running list leaves out the thinking the line above it says`() {
        val thinking = step("Thinking", id = 2, kind = "thinking", state = "running")
        assertEquals(listOf("Searched the web"), ReplySteps.rows(timeline(step("Searched the web"), thinking), isRunning = true).map { it.label })
        val searching = ReplySteps.rows(timeline(step("Searching the web", state = "running")), isRunning = true)
        assertEquals(listOf(StepState.RUNNING), searching.map { it.state })
        assertTrue(ReplySteps.rows(timeline(thinking), isRunning = false).single().state == StepState.RUNNING)
    }

    private fun opening(label: String, id: Int, kind: String = "code") = step(label, id, kind).put("opens", true)

    @Test
    fun `a step opens only when the brain says so and the turn can be asked for`() {
        val read = timeline(opening("Ran a command", 1), step("Read a file", 2, "file"), JSONObject().put("label", "No id").put("opens", true))
        assertEquals(listOf(true, false, false), ReplySteps.rows(read, isRunning = false, canOpen = true).map { it.opens })
        assertEquals(listOf(false, false, false), ReplySteps.rows(read, isRunning = false).map { it.opens })
    }

    @Test
    fun `a search opens to its pages with an older brain too`() {
        val search = step("Searched the web", 1, "search").put("pages", JSONArray(listOf(page("All", "https://sea.example"))))
        val row = ReplySteps.rows(timeline(search), isRunning = false).single()
        assertEquals(listOf(true, false), listOf(row.opens, row.hasDetails))
    }

    @Test
    fun `a fuller sentence takes the place of the label and its detail`() {
        val read = timeline(opening("Looked through your files", 1, "file").put("detail", "Downloads"), opening("Ran 2 commands", 2).put("detail", "ls"))
        val rows = ReplySteps.rows(read, false, canOpen = true, sentences = mapOf(1L to "Looked at the files in Downloads", 2L to "Ran 2 commands"))
        assertEquals(listOf("Looked at the files in Downloads" to "", "Ran 2 commands" to "ls"), rows.map { it.label to it.detail })
    }

    @Test
    fun `a step that lost its words keeps none of its sentence`() {
        val emptied = JSONObject().put("id", 1).put("kind", "file").put("state", "done")
        assertEquals("File", ReplySteps.rows(timeline(emptied), false, canOpen = true, sentences = mapOf(1L to "Read secret.txt")).single().label)
    }

    @Test
    fun `a finished reply is summed up in one line`() {
        val read = timeline(step("Thought it through", 1, "thinking"), opening("Read a file", 2, "file"), opening("Ran a command", 3),
            opening("Read a file", 4, "file"), step("Checked the answer", 5, "check"), step("Loaded the model", 6), step("Wrote the answer", 7, "writing"))
        assertEquals("Read 2 files, ran a command", ReplySteps.summary(read))
        assertEquals("Read 5 pages, searched the web", ReplySteps.summary(timeline(step("Read 4 pages", 1, "read"),
            step("Searched the web", 2, "search"), step("Read a page", 3, "read"), step("Searched the web", 4, "search"))))
        assertEquals("Checked the weather", ReplySteps.summary(timeline(opening("Checked the weather", 1, "other"))))
    }

    @Test
    fun `a reply that only thought says for how long`() {
        assertEquals("Thought for 12s", ReplySteps.summary(timeline(step("Thought it through", 1, "thinking"), ms = 12_000)))
    }

    @Test
    fun `a kept step still says that it opens`() {
        val read = timeline(opening("Ran a command", 1), step("Read a file", 2, "file"))
        assertEquals(read, ReplySteps.read(ReplySteps.toJson(read)))
        assertEquals(listOf(true, false), read.steps.map { it.opens })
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
        assertEquals(listOf("Thought it through"), rows.map { it.label })
    }
}
