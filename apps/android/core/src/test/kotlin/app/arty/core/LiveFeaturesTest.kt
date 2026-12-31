package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class LiveFeaturesTest {
    private fun held(state: String, kind: String = "send", left: Double? = 5.0, summary: String = "Email to Robin") =
        HeldItem("a1", "email_send", kind, summary, state, left)

    @Test
    fun `only holds that can still be stopped are shown`() {
        val shown = HeldView.toShow(listOf(held("waiting"), held("counting"), held("running"), held("done"), held("failed"), held("cancelled")))
        assertEquals(listOf("waiting", "counting"), shown.map { it.state })
    }

    @Test
    fun `the hold line counts down and says what will happen`() {
        assertEquals("Sending in 5 seconds: Email to Robin", HeldView.line(held("counting", left = 4.2)))
        assertEquals("Sending in 1 second: Email to Robin", HeldView.line(held("counting", left = 1.0)))
        assertEquals("Deleting in 10 seconds: Email to Robin", HeldView.line(held("counting", "delete", 10.0)))
        assertEquals("Sending now: Email to Robin", HeldView.line(held("counting", left = 0.0)))
        assertEquals("Sending once the reply ends: Email to Robin", HeldView.line(held("waiting", left = null)))
        assertEquals("Sending once the reply ends: a message", HeldView.line(held("waiting", left = null, summary = "")))
        assertEquals("Deleting once the reply ends: something", HeldView.line(held("waiting", "delete", null, "")))
    }

    @Test
    fun `the countdown runs down locally between polls`() {
        val item = held("counting", left = 9.0)
        assertEquals("Sending in 9 seconds: Email to Robin", HeldView.line(item, 0.0))
        assertEquals("Sending in 7 seconds: Email to Robin", HeldView.line(item, 2.5))
        assertEquals("Sending now: Email to Robin", HeldView.line(item, 9.5))
    }

    @Test
    fun `the announcement changes with the holds and not with the seconds`() {
        val early = listOf(held("counting", left = 9.0))
        val later = listOf(held("counting", left = 3.0))
        assertEquals(HeldView.announcement(early), HeldView.announcement(later))
        assertEquals("Arty is holding 1 thing. Undo is available.", HeldView.announcement(early))
        assertEquals("Arty is holding 2 things. Undo is available.", HeldView.announcement(early + early))
        assertEquals("", HeldView.announcement(emptyList()))
    }

    @Test
    fun `a stopped hold says undone in plain words`() {
        assertEquals("Undone. Arty won't send that.", HeldView.confirmation("send"))
        assertEquals("Undone. Arty won't delete that.", HeldView.confirmation("delete"))
    }

    @Test
    fun `a request that is already in flight is not started twice`() {
        val flight = InFlight<String>()
        assertTrue(flight.tryStart("later"))
        assertFalse(flight.tryStart("later"))
        assertTrue(flight.tryStart("rate:a:1"))
        assertTrue(flight.isRunning("later"))
        flight.finish("later")
        assertFalse(flight.isRunning("later"))
        assertTrue(flight.tryStart("later"))
    }

    @Test
    fun `the wait note only shows when replies are delayed`() {
        assertNull(WaitNote.text(null))
        assertNull(WaitNote.text(WaitInfo(false, "training", 180)))
        assertEquals(
            "Arty's computer is busy training, so replies are slow. A reply would take about 3 minutes. " +
                "Arty may offer to answer later: say yes and the answer shows up under More > Answer later.",
            WaitNote.text(WaitInfo(true, "training", 150)),
        )
        assertEquals("Arty is busy, so replies are slow.", WaitNote.text(WaitInfo(true, "something new", null)))
        assertEquals("less than a minute", WaitNote.estimateWords(20))
        assertEquals("about 1 minute", WaitNote.estimateWords(60))
        assertEquals("about 2 minutes", WaitNote.estimateWords(110))
    }

    private val iphone = java.io.File("../../ios/js")

    @Test
    fun `the brain's words for the wait are shown as they are, with the offer only while the computer is busy`() {
        val words = "The GPU is training my own model, so replies are slow. A reply would take about 3 minutes."
        val offer = " Arty may offer to answer later: say yes and the answer shows up under More > Answer later."
        assertEquals(words + offer, WaitNote.text(WaitInfo(true, "training", 150, words)))
        assertEquals("Arty is answering another chat first.", WaitNote.text(WaitInfo(true, "", null, "Arty is answering another chat first.", isBusy = false)))
        assertNull(WaitNote.text(WaitInfo(false, "", null, words)))
        assertTrue("Arty may offer to answer later: say yes and the answer shows up under" in iphone.resolve("live.js").readText())
    }

    @Test
    fun `only a waiting question behind another can go first, and only a job that waits or runs can be cancelled`() {
        fun item(status: String, place: Int?) = LaterItem("1", "q", status, null, 1.0, place = place)
        assertTrue(LaterView.canGoFirst(item("waiting", 2)))
        for (other in listOf(item("waiting", 1), item("waiting", null), item("answering", 2))) assertFalse(LaterView.canGoFirst(other))
        fun job(status: String) = LaterJob(7, "Tidy up", status, null, null, 1.0)
        assertEquals(listOf("queued", "running"), listOf("queued", "running", "waiting", "done", "failed").filter { LaterView.canCancel(job(it)) })
        assertEquals(listOf("queued", "running", "waiting"), listOf("queued", "running", "waiting", "done", "failed").filter { LaterView.anyInProgress(emptyList(), listOf(job(it))) })
        assertEquals("Waiting, number 2 in line", LaterView.state(item("waiting", 2).copy(stateWords = "Waiting, number 2 in line")))
        assertEquals("Being answered now", LaterView.state(item("answering", null)))
    }

    @Test
    fun `the reason is asked for in the iPhone's words and is no longer than the brain takes`() {
        val theirs = iphone.resolve("ratingreason.js").readText()
        for (rating in listOf(Ratings.UP, Ratings.DOWN)) assertTrue("$rating: \"${Ratings.reasonQuestion(rating)}\"" in theirs, rating)
        assertTrue("MAX_REASON_CHARS = ${Ratings.MAX_REASON_CHARS};" in theirs)
        assertTrue("\"${Ratings.REASON_KEPT}\"" in iphone.resolve("chat.js").readText())
    }

    @Test
    fun `only a waiting item can be cancelled`() {
        fun item(status: String) = LaterItem("1", "a question", status, null, 1.0)
        assertTrue(LaterView.canCancel(item("waiting")))
        listOf("answering", "done", "failed", "cancelled", "expired").forEach { assertFalse(LaterView.canCancel(item(it))) }
        assertTrue(LaterView.anyInProgress(listOf(item("done"), item("answering"))))
        assertFalse(LaterView.anyInProgress(listOf(item("done"), item("expired"))))
        assertEquals("Waiting for Arty's computer to be free", LaterView.statusWords("waiting"))
        assertEquals("Unknown state", LaterView.statusWords("odd"))
    }

    @Test
    fun `forget minutes accept whole numbers from 1 to 1440 only`() {
        assertEquals(1, ForgetWindow.minutes("1"))
        assertEquals(1440, ForgetWindow.minutes(" 1440 "))
        assertEquals(10, ForgetWindow.minutes("10"))
        listOf("0", "1441", "-3", "1.5", "ten", "", " ", "99999", "123456789012").forEach { assertNull(ForgetWindow.minutes(it), it) }
    }

    @Test
    fun `the forget summary says what went`() {
        assertEquals("Arty had learned nothing in the last 10 minutes.", ForgetWindow.summary(0, emptyList(), 10))
        assertEquals("Forgot 1 fact from the last 5 minutes.", ForgetWindow.summary(1, emptyList(), 5))
        assertEquals("Forgot 1 fact from the last minute.", ForgetWindow.summary(1, emptyList(), 1))
        assertEquals("Forgot 3 facts from the last 60 minutes. The name Robin went too.", ForgetWindow.summary(3, listOf("Robin"), 60))
        assertEquals("Forgot 3 facts from the last 60 minutes. The names Robin, Nova went too.", ForgetWindow.summary(3, listOf("Robin", "Nova"), 60))
    }

    @Test
    fun `learned lines say when and how`() {
        val now = 1_000_000.0
        fun line(secondsAgo: Double, source: String?) = Learned.line(LearnedFact("Robin", "likes tea", now - secondsAgo, source), now)
        assertEquals("just now, picked out of a chat", line(20.0, "chat"))
        assertEquals("5 minutes ago, saved by Arty with its memory tools", line(300.0, "tool"))
        assertEquals("1 minute ago", line(60.0, null))
        assertEquals("3 hours ago, added from an app", line(3 * 3600.0, "app"))
        assertEquals("1 hour ago", line(3600.0, null))
        assertEquals("2 days ago", line(2 * 86400.0, null))
        assertEquals("just now", line(-30.0, "other"))
    }

    @Test
    fun `chat ids are plain ids only`() {
        assertEquals("1f0c-77aa_X", ChatIds.plain("1f0c-77aa_X"))
        assertEquals("2f1c2b3a-4d5e-4f60-8a7b-0123456789ab", ChatIds.plain("2f1c2b3a-4d5e-4f60-8a7b-0123456789ab"))
        listOf("", "has space", "a/b", "a\nb", "x".repeat(101)).forEach { assertNull(ChatIds.plain(it)) }
        assertEquals("x".repeat(100), ChatIds.plain("x".repeat(100)))
    }

    @Test
    fun `only Arty's own models are rated`() {
        listOf("auto", "Arty", "arty/qwen").forEach { assertTrue(Ratings.usesArtyBrain(it), it) }
        listOf("", "solo/x", "remote/y", "arty/remote/z", "gpt").forEach { assertFalse(Ratings.usesArtyBrain(it), it) }
    }

    @Test
    fun `thumbs are hidden for private models and failed or empty replies`() {
        val models = listOf(ModelOption("Arty", "Arty"), ModelOption("arty/nova", "Nova", model = "nova", private = true))
        fun can(known: Boolean = true, model: String = "Arty", replyModel: String? = null, failed: Boolean = false, refused: Boolean = false, content: String = "Hi", role: String = "assistant") =
            Ratings.canRate(role, content, failed, refused, model, replyModel, models, known)
        assertTrue(can())
        assertFalse(can(known = false))
        assertFalse(can(known = false, model = "arty/nova"))
        assertFalse(can(model = "arty/nova"))
        assertFalse(can(replyModel = "nova"))
        assertFalse(can(failed = true))
        assertFalse(can(refused = true))
        assertFalse(can(content = " "))
        assertFalse(can(role = "user"))
        assertFalse(can(model = "remote/x"))
    }

    @Test
    fun `403 and 404 are the quiet refusals`() {
        assertTrue(Ratings.isQuietRefusal(ArtyException(403, "private", fromBrain = true)))
        assertTrue(Ratings.isQuietRefusal(ArtyException(404, "not in history", fromBrain = true)))
        assertFalse(Ratings.isQuietRefusal(ArtyException(500, "broken", fromBrain = true)))
        assertFalse(Ratings.isQuietRefusal(ArtyException(401, "no", fromBrain = true)))
        assertFalse(Ratings.isQuietRefusal(ArtyException(403, "lapsed", accessLapsed = true)))
        assertFalse(Ratings.isQuietRefusal(ArtyException(403, "an edge page")))
    }

    @Test
    fun `fallback problem text has no Java error text and no codes`() {
        val offline = Problem.text(ArtyException(0, "Can't reach Arty (connect timed out). Check your connection."), "stop that")
        assertEquals("Arty can't be reached right now. Check your connection.", offline)
        val plain = Problem.text(ArtyException(500, "Request failed (HTTP 500)."), "stop that")
        assertFalse(plain.contains("HTTP") || plain.contains("500"))
        assertEquals("Arty couldn't do that just now. Try again in a bit.", plain)
    }

    @Test
    fun `an unknown later state is not shown raw`() {
        assertEquals("Unknown state", LaterView.statusWords("exploded"))
    }

    @Test
    fun `the answer later offer is only mentioned when the computer is busy`() {
        val busy = WaitNote.text(WaitInfo(true, "training", null))!!
        val onlyOthersAhead = WaitNote.text(WaitInfo(true, "", null))!!
        assertTrue(busy.contains("answer later"))
        assertFalse(onlyOthersAhead.contains("answer later"))
        assertEquals("Arty is busy, so replies are slow.", onlyOthersAhead)
    }

    private fun fact(name: String, text: String) = LearnedFact(name, text, 1.0, "chat")

    private class Pages(val pages: Map<Int, LearnedPage>) {
        var failNext = false
        fun fetch(offset: Int): LearnedPage {
            if (failNext) throw ArtyException(503, "down", fromBrain = true)
            return pages.getValue(offset)
        }
    }

    @Test
    fun `a repeated fact on the next page is not added twice`() {
        val pages = Pages(mapOf(
            0 to LearnedPage(listOf(fact("Robin", "a"), fact("Robin", "b")), 2),
            2 to LearnedPage(listOf(fact("Robin", "b"), fact("Robin", "c")), null),
        ))
        val feed = LearnedFeed(pages::fetch)
        assertNull(feed.reload())
        assertNull(feed.more())
        assertEquals(listOf("a", "b", "c"), feed.facts.map { it.fact })
        assertEquals(feed.facts.size, feed.facts.map { MemoryKeys.fact(it) }.toSet().size)
        assertNull(feed.next)
    }

    @Test
    fun `a failed load keeps the list and says it failed`() {
        val pages = Pages(mapOf(0 to LearnedPage(listOf(fact("Robin", "a")), 20)))
        val feed = LearnedFeed(pages::fetch)
        feed.reload()
        pages.failNext = true
        assertEquals(503, feed.reload()?.status)
        assertTrue(feed.failed)
        assertEquals(listOf("a"), feed.facts.map { it.fact })
        pages.failNext = false
        assertNull(feed.reload())
        assertFalse(feed.failed)
    }

    @Test
    fun `an empty page ends the paging`() {
        val pages = Pages(mapOf(0 to LearnedPage(listOf(fact("Robin", "a")), 20), 20 to LearnedPage(emptyList(), 40)))
        val feed = LearnedFeed(pages::fetch)
        feed.reload()
        feed.more()
        assertNull(feed.next)
    }

    @Test
    fun `list keys cannot collide with the header and footer keys`() {
        val fixed = setOf(MemoryKeys.LEARNED_HEAD, MemoryKeys.LEARNED_EMPTY, MemoryKeys.LEARNED_FAILED, MemoryKeys.LEARNED_MORE, MemoryKeys.LEARNED_END)
        listOf("learned-head", "learned-more", "learned-end", "learned-empty", "learned-failed").forEach { name ->
            assertFalse(MemoryKeys.entity(name) in fixed)
            assertFalse(MemoryKeys.fact(fact(name, "x")) in fixed)
        }
        assertFalse(MemoryKeys.entity("Robin") == MemoryKeys.fact(fact("Robin", "")))
    }

    @Test
    fun `the same notice is not shown again until it changes or five minutes pass`() {
        var now = 0L
        val gate = NoticeGate { now }
        assertTrue(gate.allow("Arty couldn't load it."))
        now += 15_000
        assertFalse(gate.allow("Arty couldn't load it."))
        now += 15_000
        assertFalse(gate.allow("Arty couldn't load it."))
        assertTrue(gate.allow("Something else."))
        assertTrue(gate.allow("Arty couldn't load it."))
        now += NoticeGate.REPEAT_AFTER_MS + 1
        assertTrue(gate.allow("Arty couldn't load it."))
        gate.reset()
        assertTrue(gate.allow("Arty couldn't load it."))
    }

    @Test
    fun `the forget titles use the right singular`() {
        assertEquals("Forget the last minute?", ForgetWindow.title(1))
        assertEquals("Forget the last 10 minutes?", ForgetWindow.title(10))
    }

    @Test
    fun `a hold past its countdown and grace stops the ticker`() {
        val item = held("counting", left = 4.0)
        assertFalse(HeldView.pastCountdown(item, 4.0))
        assertFalse(HeldView.pastCountdown(item, 8.9))
        assertTrue(HeldView.pastCountdown(item, 9.1))
        assertFalse(HeldView.pastCountdown(held("waiting", left = null), 100.0))
    }

    @Test
    fun `the access wording names the access id and secret and one menu path`() {
        assertTrue(Problem.ACCESS_LAPSED.contains("access id or secret"))
        assertTrue(Problem.ACCESS_LAPSED.contains("speaker button, then Brain connection"))
    }

    @Test
    fun `a busy check answer for another chat is dropped`() {
        val check = WaitCheck()
        val ticket = check.begin("chat-a")
        assertTrue(check.shouldApply(ticket, "chat-a"))
        assertFalse(check.shouldApply(ticket, "chat-b"))
    }

    @Test
    fun `a busy check answer from an old turn is dropped`() {
        val check = WaitCheck()
        val old = check.begin("chat-a")
        val current = check.begin("chat-a")
        assertFalse(check.shouldApply(old, "chat-a"))
        assertTrue(check.shouldApply(current, "chat-a"))
    }

    @Test
    fun `a cancelled busy check is dropped`() {
        val check = WaitCheck()
        val ticket = check.begin("chat-a")
        check.cancel()
        assertFalse(check.shouldApply(ticket, "chat-a"))
    }

    @Test
    fun `the job's own wait wins over a late busy check`() {
        val check = WaitCheck()
        val ticket = check.begin("chat-a")
        check.jobSpoke()
        assertFalse(check.shouldApply(ticket, "chat-a"))
        val next = check.begin("chat-a")
        assertTrue(check.shouldApply(next, "chat-a"))
    }

    @Test
    fun `a plain redirect keeps the app's own words on every screen`() {
        val error = ArtyException(301, "Arty's address sent the app somewhere else. Use its full https address in Brain connection.")
        assertEquals(error.message, Problem.text(error, "stop that"))
        assertTrue(error.message!!.contains("Brain connection"))
        assertFalse(error.message!!.contains(" in Connection"))
    }

    @Test
    fun `a partly applied memory change says so after the done words`() {
        assertEquals("Forgotten. It's out of my memory, but not everything worked.",
            MemoryWarning.shown("Forgotten.", "It's out of my memory, but not everything worked."))
        assertEquals("Forgotten.", MemoryWarning.shown("Forgotten.", null))
        assertEquals("Forgotten.", MemoryWarning.shown("Forgotten.", "  "))
    }

    @Test
    fun `only an answered item with an answer can be shared`() {
        assertTrue(ShareView.canShare(LaterItem("4", "q", "done", "A redwood.", 1.0)))
        assertFalse(ShareView.canShare(LaterItem("4", "q", "done", null, 1.0)))
        assertFalse(ShareView.canShare(LaterItem("5", "q", "waiting", null, 1.0)))
        assertEquals("later:4", ShareView.key(ShareView.LATER, "4"))
        assertEquals("task:4", ShareView.key(ShareView.TASK, "4"))
    }

    @Test
    fun `share lengths run from a day to thirty days with a week first`() {
        assertEquals(listOf(168, 24, 720), ShareView.LENGTHS.map { it.hours })
        assertEquals("1 week", ShareView.LENGTHS.first().label)
    }

    @Test
    fun `the reach line says in one plain line where a link opens`() {
        assertEquals("Works anywhere", ShareView.reachWords("anywhere"))
        assertEquals("Only opens on your home network", ShareView.reachWords("home"))
        assertEquals("Only opens on your home network", ShareView.reachWords(""))
        assertEquals("Only opens on your home network", ShareView.reachWords("public"))
    }

    @Test
    fun `each share refusal has its own plain line`() {
        assertEquals("Only a finished answer can be shared.", ShareView.failureWords(409))
        assertEquals("Too many share links are live. Revoke some first.", ShareView.failureWords(429))
        assertEquals("That answer is too long to share.", ShareView.failureWords(413))
        assertEquals("That answer is gone.", ShareView.failureWords(404))
        assertNull(ShareView.failureWords(500))
    }
}
