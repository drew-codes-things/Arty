package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class PagesOfTheBrainTest {
    private fun source(name: String) = File("src/main/kotlin/app/arty/$name").readText()

    private fun body(name: String, start: String, end: String) = source(name).also { assertEquals(2, it.split(start).size, start) }.substringAfter(start).substringBefore(end)

    @Test
    fun `a kept rating asks for a reason under its own reply, a rating taken back asks nothing`() {
        val rate = body("ArtyViewModel.kt", "    fun rate(index: Int, value: String) {", "\n    }\n")
        assertTrue("openReason.ask(" in rate.substringAfter("is RatingOutcome.Saved -> {"))
        assertEquals(1, rate.split("openReason.ask(").size - 1)
        assertTrue("\n    val openReason = OpenReason()\n" in source("ArtyViewModel.kt"))
        assertTrue("if (openReason.isAbout(target)) openReason.close()" in rate.substringBefore("if (reply.rating == value)"))
        assertTrue("vm.reasonAskedFor(index)?.let { ReasonForm(vm, it, isBusy = vm.ratingBusy(index)) }" in source("ui/ChatScreen.kt"))
        assertEquals(
            "openReason.under(current.id, current.messages.getOrNull(index)?.identity())",
            body("ArtyViewModel.kt", "    fun reasonAskedFor(index: Int): RatingReason? =", "\n\n").trim(),
        )
    }

    @Test
    fun `the model picker tells the check-up of the model in use and of each model`() {
        val chat = source("ui/ChatScreen.kt")
        for (part in listOf("TurnStatus.tierLine(models, current)", "if (tierLine.isNotEmpty()) {\n                Text(tierLine,",
            "if (model.tierLabel.isNotBlank()) {\n                Text(model.tierLabel,")) assertTrue(part in chat, part)
    }

    @Test
    fun `a second tap while the first is on its way does nothing`() {
        for (start in listOf(
            "    private fun whileRating(conversationId: String, target: MessageIdentity, step: suspend () -> Unit) {\n        val key = ratingKey(conversationId, target)\n",
            "    private fun changeLater(key: String, whatFailed: String, change: () -> String) {\n",
        )) {
            val guarded = body("ArtyViewModel.kt", start, "\n    }\n")
            assertTrue(guarded.startsWith("        if (!inFlight.tryStart(key)) return\n"), start)
            assertTrue("inFlight.finish(key)" in guarded.substringAfter("} finally {").substringBefore("}"), start)
        }
    }

    @Test
    fun `Answer next moves a question forward, Cancel ends a job, and the page keeps the jobs`() {
        val front = body("ArtyViewModel.kt", "    fun answerNext(item: LaterItem) = ", "\n    }\n")
        assertEquals("changeLater(\"front:\${item.id}\", \"move that to the front\") {\n        client.answerNext(item.id)\n        \"Moved to the front\"", front)
        val cancel = body("ArtyViewModel.kt", "    fun cancelJob(job: LaterJob) = ", "\n    }\n")
        assertEquals("changeLater(\"cancel-job:\${job.id}\", \"cancel that\") {\n        client.decideTask(job.id, \"cancel\")\n        \"Cancelled.\"", cancel)
        val load = body("ArtyViewModel.kt", "    private suspend fun loadLater() {", "\n    }\n")
        assertTrue("later = page.items\n        laterJobs = page.jobs" in load)
    }

    @Test
    fun `a job is only cancelled by a second tap within a moment`() {
        val button = body("ui/OwnPcScreen.kt", "fun TwoStepButton(", "\n}\n")
        assertTrue("if (isArmed) onConfirm()\n        isArmed = !isArmed" in button)
        assertTrue("delay(CONFIRM_MS)\n        isArmed = false" in button)
        assertTrue(button.substringAfter("{\n").startsWith("    var isArmed by remember { mutableStateOf(false) }\n"))
        assertTrue("private const val CONFIRM_MS = 4_000L\n" in source("ui/OwnPcScreen.kt"))
        assertEquals(1, button.split("onConfirm()").size - 1)
    }

    @Test
    fun `Send gives the reason to the brain and Skip sends nothing`() {
        val form = body("ui/LiveBars.kt", "fun ReasonForm(", "\n}\n")
        assertTrue("onClick = { vm.sendReason(asked) }, enabled = !isBusy) { Text(\"Send\") }" in form)
        assertTrue("value = vm.openReason.typed, onValueChange = vm.openReason::type," in form)
        assertTrue("ArtyTextButton(\"Skip\", onClick = vm.openReason::close," in form)
        val send = body("ArtyViewModel.kt", "    fun sendReason(asked: RatingReason) {", "\n    }\n")
        assertTrue(send.trim().startsWith("val reason = openReason.typed.trim().ifEmpty { return openReason.close() }"))
        assertTrue("client.rate(asked.reply, asked.rating, asked.question, reason)" in send)
        assertTrue("openReason.closeAfter(asked)" in send.substringAfter("Ratings.REASON_KEPT"))
    }

    @Test
    fun `Answer later shows the brain's words, a way to go first and the jobs`() {
        val screen = source("ui/LaterScreen.kt")
        for (part in listOf(
            "LaterHead(LaterView.state(item), item.created)", "if (LaterView.canGoFirst(item)) {", "onClick = { vm.answerNext(item) }",
            "JobCard(job, onCancel = { vm.cancelJob(job) })", "if (LaterView.canCancel(job)) TwoStepButton(\"Cancel\", \"Tap again to cancel\", enabled = true, onConfirm = onCancel",
            "LaterView.anyInProgress(vm.later, vm.laterJobs)", "if (vm.later.isEmpty() && vm.laterJobs.isEmpty() && !vm.loading) EmptyState(",
        )) assertTrue(part in screen, part)
    }

    @Test
    fun `the Memory page says under a fact where it came from`() {
        assertTrue("origins.of(entity.name, fact)?.let { Text(it," in source("ui/ManageScreens.kt"))
        assertTrue(body("ui/ManageScreens.kt", "fun MemoryScreen(", "\n}\n").contains("LaunchedEffect(Unit) { vm.refreshMemory(); vm.refreshLearned() }"))
        for (start in listOf("    fun refreshMemory() = load {", "    private suspend fun reloadMemory() {")) {
            assertTrue("loadMemoryOrigins()" in body("ArtyViewModel.kt", start, "\n    }\n").substringAfter("client.memory()"), start)
        }
        assertEquals(
            "memoryOrigins = try {\n            withContext(Dispatchers.IO) { client.memoryOrigins() }\n        } catch (error: ArtyException) {\n            MemoryOrigins()\n        }",
            body("ArtyViewModel.kt", "    private suspend fun loadMemoryOrigins() {", "\n    }\n").trim(),
        )
    }
}
