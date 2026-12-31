package app.arty

import android.app.Application
import app.arty.core.ArtyClient
import app.arty.core.ArtyConfig
import app.arty.core.ConnectionCard
import app.arty.core.EngineModels
import app.arty.core.SettingsPages
import app.arty.core.SettingsStep
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import kotlin.concurrent.thread
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SettingsShelfTest {
    private val asked = CopyOnWriteArrayList<String>()
    private val changes = CopyOnWriteArrayList<Map<String, Any>>()
    @Volatile private var running: String? = null
    @Volatile private var isSilent = false
    @Volatile private var refusal: String? = null
    @Volatile private var warning = ""
    @Volatile private var statusOfYes = 200
    @Volatile private var lettersKept = Int.MAX_VALUE
    @Volatile private var isFirstYesDropped = false
    @Volatile private var isEveryAskDropped = false
    @Volatile private var replyOfYes: String? = null
    @Volatile private var models = """{"name":"main:8b"},{"name":"spare:7b"}"""
    @Volatile private var isChangeDue = CountDownLatch(0)
    @Volatile private var isPollDue = CountDownLatch(0)
    private val server = ServerSocket(0, 0, InetAddress.getByName("127.0.0.1"))
    private val answering = thread {
        while (!server.isClosed) {
            try {
                server.accept().use(::answer)
            } catch (closed: SocketException) {
                break
            }
        }
    }
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default.limitedParallelism(1))
    private val settings =
        SettingsViewModel(Application(), { ArtyClient(ArtyConfig("http://127.0.0.1:${server.localPort}", KEY)) }, { 0L }, scope, lookAgainMs = 10)

    @AfterTest
    fun stop() {
        isChangeDue.countDown()
        isPollDue.countDown()
        server.close()
        answering.join()
    }

    private fun answer(caller: Socket) {
        val lines = caller.getInputStream().bufferedReader()
        val (method, path) = lines.readLine().split(" ")
        val length = generateSequence(lines::readLine).takeWhile { it.isNotEmpty() }.toList()
            .firstOrNull { it.startsWith("Content-Length:", ignoreCase = true) }?.substringAfter(":")?.trim()?.toInt() ?: 0
        val sent = CharArray(length).also { letters -> repeat(length) { letters[it] = lines.read().toChar() } }.concatToString()
        val isProof = path.startsWith("/v1/identity")
        if (!isProof) asked += "$method $path"
        val (status, reply) = when {
            isProof -> 200 to """{"proofs":["${ArtyClient.identityProof(KEY, path.substringAfter("nonce="))}"]}"""
            isSilent -> 503 to "{}"
            path == PROGRESS -> 200 to """{"downloading":${running ?: "null"}}"""
            method == "GET" -> 200 to LISTING.replace("RUNNING", running ?: "null").replace("MODELS", models)
            else -> changed(JSONObject(sent).toMap()).let { (status, whole) -> status to if (isCut(sent)) whole.take(lettersKept) else whole }
        }
        if (path == PROGRESS) isPollDue.await()
        val isDroppedOnce = isFirstYesDropped && CODE in sent && changes.count { it["agreed"] == CODE } == 1
        if (method == "POST" && (isCut(sent) && lettersKept == 0 || isDroppedOnce || isEveryAskDropped)) return
        caller.getOutputStream().write("HTTP/1.1 $status Told\r\nContent-Length: ${reply.length}\r\nConnection: close\r\n\r\n$reply".toByteArray())
    }

    private fun isCut(sent: String) = CODE in sent || "\"cancel\"" in sent

    private fun changed(sent: Map<String, Any>): Pair<Int, String> {
        changes += sent
        isChangeDue.await()
        refusal?.let { return 409 to """{"error":{"message":"$it"}}""" }
        if (sent["action"] != "cancel" && sent["agreed"] != CODE) return 409 to """{"error":{"message":"Really?","type":"needs_approval","agree":"$CODE"}}"""
        running = if (sent["action"] == "download") """{"name":"some:8b","total":100,"completed":1}""" else null
        if (isFirstYesDropped && changes.count { it["agreed"] == CODE } > 1) return 404 to """{"error":{"message":"No such model."}}"""
        return (if (sent["agreed"] == CODE) statusOfYes else 200) to (replyOfYes ?: """{"done":true,"warning":"$warning"}""")
    }

    private fun waitFor(what: String, isThere: () -> Boolean) {
        val end = System.nanoTime() + LONGEST_WAIT_NS
        while (!isThere()) {
            assertTrue(System.nanoTime() < end, "waited in vain for $what")
            Thread.sleep(5)
        }
    }

    private fun openPage() {
        settings.openShelf()
        waitFor("the models") { settings.shelf != null && !settings.isLoading }
    }

    @Test
    fun `a download starts only after the yes to Arty's question`() {
        openPage()
        val step = settings.offerStep(0)
        settings.downloadModel("some:8b")
        waitFor("the question") { settings.steps[step] == SettingsStep.AskYes(listOf("Really?"), agree = CODE) }
        assertEquals(setOf(step), settings.steps.keys)
        settings.sayNo(step)
        assertNull(settings.steps[step])
        assertEquals(listOf<Map<String, Any>>(mapOf("action" to "download", "model" to "some:8b")), changes)
        settings.downloadModel("some:8b")
        waitFor("the question again") { settings.steps[step] is SettingsStep.AskYes }
        settings.sayYes(step, "")
        waitFor("the running download") { settings.modelDownload?.name == "some:8b" }
        assertEquals(mapOf<String, Any>("action" to "download", "model" to "some:8b", "agreed" to CODE), changes.last())
    }

    @Test
    fun `removing asks too, stands under its own model and says when it is done`() {
        openPage()
        settings.removeModel("spare:7b")
        waitFor("the question") { settings.steps.keys == setOf(SettingsViewModel.rowStep(1)) }
        assertTrue(settings.offerStep(0) !in setOf(SettingsViewModel.rowStep(0), SettingsViewModel.rowStep(1)))
        settings.sayYes(SettingsViewModel.rowStep(1), "")
        waitFor("the end of it") { settings.said == EngineModels.REMOVED }
        assertEquals(mapOf<String, Any>("action" to "remove", "model" to "spare:7b", "agreed" to CODE), changes.last())
    }

    @Test
    fun `choosing a card asks under its own model, then loads the page again and says the warning or that it changed`() {
        for ((told, said) in listOf("" to EngineModels.CARD_CHANGED, "Not noted." to "Not noted.")) {
            warning = told
            openPage()
            changes.clear()
            val looks = asked.count { it == "GET /v1/engine/models" }
            settings.chooseCard("spare:7b", "GPU-b")
            waitFor("the question") { settings.steps.isNotEmpty() }
            val step = settings.cardStep(1)
            assertEquals(mapOf<Long, SettingsStep>(step to SettingsStep.AskYes(listOf("Really?"), agree = CODE)), settings.steps)
            assertTrue(step !in listOf(SettingsViewModel.rowStep(0), SettingsViewModel.rowStep(1), settings.offerStep(0)))
            settings.sayYes(step, "")
            waitFor("the page again") { settings.said == said && asked.count { it == "GET /v1/engine/models" } == looks + 1 && !settings.isLoading }
            val first = mapOf<String, Any>("action" to "choose_card", "model" to "spare:7b", "card" to "GPU-b", "via" to "android")
            assertEquals(listOf(first, first + ("agreed" to CODE)), changes)
            assertEquals(emptyMap(), settings.steps)
        }
    }

    @Test
    fun `when the answer to a yes is lost the page says that it may have worked and is read again`() {
        val changesOfModels = listOf(
            { settings.chooseCard("spare:7b", "GPU-b") } to { settings.cardStep(1) }, { settings.removeModel("spare:7b") } to { SettingsViewModel.rowStep(1) },
        )
        for ((status, kept) in listOf(200 to 0, 200 to 9, 504 to 9)) for ((change, step) in changesOfModels) {
            statusOfYes = status
            lettersKept = kept
            openPage()
            val looks = asked.count { it == "GET /v1/engine/models" }
            change()
            waitFor("the question") { settings.steps[step()] is SettingsStep.AskYes }
            settings.sayYes(step(), "")
            waitFor("the end of it") {
                settings.steps[step()] is SettingsStep.Refused || asked.count { it == "GET /v1/engine/models" } > looks && !settings.isLoading
            }
            assertEquals("Arty's answer got lost, so it may have worked or still be going on: check the list on this page.", settings.said)
            assertEquals(looks + 1, asked.count { it == "GET /v1/engine/models" })
            assertEquals(emptyMap(), settings.steps)
            settings.saidAloud()
        }
    }

    @Test
    fun `a firm no to a yes is told as it is`() {
        statusOfYes = 503
        openPage()
        settings.chooseCard("spare:7b", "GPU-b")
        waitFor("the question") { settings.steps[settings.cardStep(1)] is SettingsStep.AskYes }
        settings.sayYes(settings.cardStep(1), "")
        waitFor("the refusal") { settings.steps[settings.cardStep(1)] is SettingsStep.Refused }
        assertNull(settings.said)
    }

    private fun sayYesToRemoving() {
        openPage()
        settings.removeModel("spare:7b")
        waitFor("the question") { settings.steps[SettingsViewModel.rowStep(1)] is SettingsStep.AskYes }
        settings.sayYes(SettingsViewModel.rowStep(1), "")
        waitFor("the end of it") { !settings.isSending && !settings.isLoading && (settings.said != null || settings.steps.values.any { it is SettingsStep.Refused }) }
    }

    @Test
    fun `a yes is sent once and a dropped connection leaves it unknown`() {
        isFirstYesDropped = true
        sayYesToRemoving()
        assertEquals(EngineModels.MAY_HAVE_WORKED, settings.said)
        assertEquals(1, changes.count { it["agreed"] == CODE })
        assertEquals(2, asked.count { it == "GET /v1/engine/models" })
    }

    @Test
    fun `a bare 500 after a yes leaves it unknown`() {
        statusOfYes = 500
        sayYesToRemoving()
        assertEquals(EngineModels.MAY_HAVE_WORKED, settings.said)
        assertEquals(2, asked.count { it == "GET /v1/engine/models" })
    }

    @Test
    fun `a 500 in the brain's own words is told as it is`() {
        statusOfYes = 500
        replyOfYes = """{"error":{"message":"The engine said no."}}"""
        sayYesToRemoving()
        assertNull(settings.said)
    }

    @Test
    fun `a cancel whose answer is lost may have worked and the list is read again`() {
        running = """{"name":"some:8b","total":100,"completed":1}"""
        for (kept in listOf(0, 9)) {
            lettersKept = kept
            openPage()
            changes.clear()
            val looks = asked.count { it == "GET /v1/engine/models" }
            settings.cancelDownload("some:8b")
            waitFor("the end of it") { !settings.isSending && !settings.isLoading && (settings.said != null || settings.steps.isNotEmpty()) }
            assertEquals(EngineModels.MAY_HAVE_WORKED, settings.said)
            assertEquals(1, changes.size)
            assertEquals(looks + 1, asked.count { it == "GET /v1/engine/models" })
            settings.saidAloud()
        }
    }

    @Test
    fun `a yes or a cancel that never left says that it wasn't sent, a first press only why`() {
        running = """{"name":"some:8b","total":100,"completed":1}"""
        openPage()
        settings.removeModel("spare:7b")
        waitFor("the question") { settings.steps[SettingsViewModel.rowStep(1)] is SettingsStep.AskYes }
        server.close()
        answering.join()
        fun refusal(step: Long): String {
            waitFor("the refusal") { !settings.isSending && settings.steps[step] is SettingsStep.Refused }
            return (settings.steps[step] as SettingsStep.Refused).message
        }
        settings.sayYes(SettingsViewModel.rowStep(1), "")
        val unsentYes = refusal(SettingsViewModel.rowStep(1))
        settings.cancelDownload("some:8b")
        val unsentCancel = refusal(SettingsViewModel.NORMAL)
        settings.removeModel("spare:7b")
        val unsentPress = refusal(SettingsViewModel.rowStep(1))
        for (words in listOf(unsentYes, unsentCancel)) assertTrue(words.startsWith("That wasn't sent, so nothing changed. Can't reach Arty"), words)
        assertTrue(unsentPress.startsWith("Can't reach Arty"), unsentPress)
        assertNull(settings.said)
    }

    @Test
    fun `an answer lost before any yes is only the error`() {
        openPage()
        isEveryAskDropped = true
        settings.removeModel("spare:7b")
        waitFor("the error") { settings.steps[SettingsViewModel.rowStep(1)] is SettingsStep.Refused }
        assertNull(settings.said)
    }

    @Test
    fun `a card is chosen with a button that wraps, names card and model, and is off and selected for the current one`() {
        val page = File("src/main/kotlin/app/arty/ui/SettingsShelfPage.kt").readText()
        for (part in listOf(
            "if (model.cardChoices.isNotEmpty()) CardChoices(row, model, listing, settings)", "Text(EngineModels.PICK_A_CARD,",
            "FlowRow(", "settings.chooseCard(model.name, choice.card)",
            "enabled = !choice.isNow && listing.canChange && !settings.isSending", "selected = choice.isNow",
            "contentDescription = \"\${choice.words}, for \${model.name}\"", "PlainAnswer(settings, settings.cardStep(row), \"Yes, change it\")",
            "if (listing.cardNotice.isNotEmpty()) Notice(listing.cardNotice)",
        )) assertTrue(part in page, part)
        assertEquals("Set the graphics card to:", EngineModels.PICK_A_CARD)
    }

    @Test
    fun `a question that comes after the list changed stands under its own model, or nowhere when that is gone`() {
        for ((nowThere, places) in listOf(
            """{"name":"spare:7b"},{"name":"main:8b"}""" to setOf(SettingsViewModel.rowStep(0)), """{"name":"main:8b"},{"name":"other:7b"}""" to emptySet(),
        )) {
            models = """{"name":"main:8b"},{"name":"spare:7b"}"""
            openPage()
            changes.clear()
            isChangeDue = CountDownLatch(1)
            settings.removeModel("spare:7b")
            waitFor("the change on its way") { changes.size == 1 }
            models = nowThere
            settings.openShelf()
            isChangeDue.countDown()
            waitFor("the answer and the new list") { !settings.isSending && !settings.isLoading && settings.shelf != null }
            assertEquals(places, settings.steps.keys)
        }
    }

    @Test
    fun `a yes under a model that moved is about that model`() {
        openPage()
        isChangeDue = CountDownLatch(1)
        settings.removeModel("spare:7b")
        waitFor("the change on its way") { changes.size == 1 }
        models = """{"name":"spare:7b"},{"name":"main:8b"}"""
        settings.openShelf()
        isChangeDue.countDown()
        waitFor("the question") { settings.steps.isNotEmpty() && !settings.isLoading }
        settings.sayYes(SettingsViewModel.rowStep(0), "")
        waitFor("the end of it") { settings.said == EngineModels.REMOVED }
        assertEquals(mapOf<String, Any>("action" to "remove", "model" to "spare:7b", "agreed" to CODE), changes.last())
    }

    @Test
    fun `an answer that comes after moving to another page doesn't stand there`() {
        refusal = "It is in use."
        running = """{"name":"some:8b","total":100,"completed":1}"""
        openPage()
        isChangeDue = CountDownLatch(1)
        settings.cancelDownload("some:8b")
        waitFor("the change on its way") { changes.size == 1 }
        settings.openExtras()
        isChangeDue.countDown()
        waitFor("the answer and the other page") { !settings.isSending && settings.extras != null && !settings.isLoading }
        assertEquals(emptyMap(), settings.steps)
        assertEquals("About the change on the page you left: It is in use.", settings.said)
    }

    @Test
    fun `a question that comes after moving to another page is told there`() {
        openPage()
        isChangeDue = CountDownLatch(1)
        settings.removeModel("spare:7b")
        waitFor("the change on its way") { changes.size == 1 }
        settings.openExtras()
        isChangeDue.countDown()
        waitFor("the end of it") { !settings.isSending }
        assertEquals("The change on the page you left needs your yes, so it wasn't made. Open its page again to make it.", settings.said)
    }

    @Test
    fun `a change of a model that was being sent points to its page also from another page`() {
        openPage()
        isChangeDue = CountDownLatch(1)
        settings.typed()
        settings.removeModel("spare:7b")
        waitFor("the change on its way") { changes.size == 1 }
        settings.openHome()
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertEquals("${SettingsPages.DROPPED_WHILE_AWAY} ${SettingsPages.WAS_BEING_SENT_THERE}", settings.dropped)
    }

    @Test
    fun `a tried connection says its result on its own page only`() {
        refusal = "It didn't answer."
        val card = ConnectionCard("card", "mist", null, "Mist", "https://mist.example", "openai", emptyList(), "", "", "")
        for (hasLeft in listOf(false, true)) {
            changes.clear()
            openPage()
            isChangeDue = CountDownLatch(1)
            settings.test(card)
            waitFor("the try on its way") { changes.size == 1 }
            if (hasLeft) settings.openExtras()
            isChangeDue.countDown()
            waitFor("the end of the try") { settings.tests["card"]?.isRunning != true && !settings.isLoading }
            Thread.sleep(100)
            assertEquals(if (hasLeft) null else "It didn't answer.", settings.tests["card"]?.message)
        }
    }

    @Test
    fun `an answer goes when the page opens again and when a download ended`() {
        refusal = "It is in use."
        running = """{"name":"some:8b","total":100,"completed":1}"""
        val refused = {
            settings.removeModel("main:8b")
            waitFor("the refusal") { settings.steps.isNotEmpty() }
        }
        openPage()
        refused()
        openPage()
        assertEquals(emptyMap(), settings.steps)
        refused()
        running = null
        scope.launch { settings.followDownload() }
        waitFor("the list after the download") { settings.modelDownload == null && settings.shelf?.downloading == null && !settings.isLoading }
        assertEquals(emptyMap(), settings.steps)
    }

    @Test
    fun `a look at the download that comes back after leaving the page changes nothing, and no download stays behind`() {
        for (hasFailed in listOf(false, true)) {
            asked.clear()
            running = """{"name":"some:8b","total":100,"completed":1}"""
            openPage()
            running = null
            isSilent = hasFailed
            isPollDue = CountDownLatch(1)
            val following = scope.launch { settings.followDownload() }
            waitFor("the look on its way") { "GET $PROGRESS" in asked }
            settings.openHome()
            assertNull(settings.modelDownload)
            isPollDue.countDown()
            var wasEverOutOfSight = false
            waitFor("the end of it") { (following.isCompleted && !settings.isLoading).also { wasEverOutOfSight = wasEverOutOfSight || settings.isDownloadOutOfSight } }
            isSilent = false
            assertEquals(false to null, (wasEverOutOfSight || settings.isDownloadOutOfSight) to settings.shelf)
            assertEquals(1, asked.count { it == "GET /v1/engine/models" })
        }
    }

    @Test
    fun `a refusal is shown and asks nothing`() {
        refusal = "It is in use."
        openPage()
        settings.removeModel("main:8b")
        waitFor("the refusal") { settings.steps.isNotEmpty() }
        assertEquals(SettingsStep.Refused("It is in use."), settings.steps[SettingsViewModel.rowStep(0)])
    }

    @Test
    fun `a running download is followed until it ends, also when Arty is out of reach for a moment`() {
        running = """{"name":"some:8b","total":100,"completed":1}"""
        openPage()
        scope.launch { settings.followDownload() }
        running = """{"name":"some:8b","total":100,"completed":40}"""
        waitFor("the progress") { settings.modelDownload?.completed == 40L }
        isSilent = true
        waitFor("the word that Arty can't be reached") { settings.isDownloadOutOfSight }
        assertEquals(40L, settings.modelDownload?.completed)
        isSilent = false
        waitFor("the progress again") { !settings.isDownloadOutOfSight }
        running = null
        waitFor("the list after the download") { settings.shelf?.downloading == null && settings.modelDownload == null && !settings.isLoading }
        val looks = asked.count { it == "GET $PROGRESS" }
        Thread.sleep(100)
        assertEquals(looks, asked.count { it == "GET $PROGRESS" })
        assertEquals(2, asked.count { it == "GET /v1/engine/models" })
    }

    @Test
    fun `nothing is polled without a download or after leaving the page`() {
        openPage()
        scope.launch { settings.followDownload() }
        Thread.sleep(60)
        running = """{"name":"some:8b","total":100,"completed":1}"""
        openPage()
        scope.launch { settings.followDownload() }
        settings.openHome()
        waitFor("the way home") { !settings.isLoading }
        val looks = asked.count { it == "GET $PROGRESS" }
        Thread.sleep(100)
        assertEquals(looks, asked.count { it == "GET $PROGRESS" })
        assertNull(settings.shelf)
    }

    @Test
    fun `a download is cancelled without a question`() {
        running = """{"name":"some:8b","total":100,"completed":1}"""
        openPage()
        settings.cancelDownload("some:8b")
        waitFor("the list after it") { asked.count { it == "GET /v1/engine/models" } == 2 && settings.shelf?.downloading == null && settings.shelf != null }
        assertEquals(listOf<Map<String, Any>>(mapOf("action" to "cancel", "model" to "some:8b")), changes)
    }

    @Test
    fun `a change of a model that was just being sent points to its page`() {
        openPage()
        settings.typed()
        settings.removeModel("spare:7b")
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertEquals("${SettingsPages.DROPPED_WHILE_AWAY} ${SettingsPages.WAS_BEING_SENT_THERE}", settings.dropped)
    }

    @Test
    fun `the page stands under Arty's settings and offers a button only where it may`() {
        val home = File("src/main/kotlin/app/arty/ui/SettingsScreen.kt").readText()
        for (part in listOf("ArtyQuietButton(onClick = settings::openShelf,", "settings.shelf?.let { ShelfPage(it, settings) }")) assertTrue(part in home, part)
        val page = File("src/main/kotlin/app/arty/ui/SettingsShelfPage.kt").readText()
        for (part in listOf(
            "if (offer.whyNot.isNotEmpty()) {\n        Notice(offer.whyNot)\n    } else {\n        ArtyQuietButton(", "enabled = listing.canChange && !settings.isSending",
            "enabled = listing.canRemove(model) && !settings.isSending", "PlainAnswer(settings, SettingsViewModel.rowStep(row), \"Yes, remove it\")",
            "PlainAnswer(settings, settings.offerStep(row), \"Yes, download it\")", "StepAnswer(settings, SettingsViewModel.NORMAL)",
            "lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { settings.followDownload() }",
        )) assertTrue(part in page, part)
        for (named in listOf("settings.downloadModel(offer.name)", "settings.removeModel(model.name)", "settings.cancelDownload(download.name)")) {
            assertEquals(1, page.split(named.substringBefore('(') + "(").size - 1, named)
            assertTrue(named in page, named)
        }
        assertTrue("MarkdownText" !in page && "LinkAnnotation" !in page)
        assertEquals(2_000L, EngineModels.LOOK_AGAIN_MS)
    }

    private companion object {
        const val KEY = "arty-own-key"
        const val CODE = "c0de"
        const val PROGRESS = "/v1/engine/models/download"
        const val LISTING = """{"can_change":true,"models":[MODELS],"offers":[{"name":"some:8b","bytes":5,"fits":"fits"}],"downloading":RUNNING}"""
        const val LONGEST_WAIT_NS = 10_000_000_000L
    }
}
