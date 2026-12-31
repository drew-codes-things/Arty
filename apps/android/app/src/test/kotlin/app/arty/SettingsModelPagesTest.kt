package app.arty

import android.app.Application
import app.arty.core.ArtyClient
import app.arty.core.ArtyConfig
import app.arty.core.SettingsPages
import app.arty.core.SettingsStep
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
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

class SettingsModelPagesTest {
    private val changes = CopyOnWriteArrayList<Map<String, Any>>()
    private val looks = CopyOnWriteArrayList<String>()
    private var isTrusted = false
    private var isAnswerDue = CountDownLatch(0)
    private var secondModel = ""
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
    private val settings = SettingsViewModel(Application(), { ArtyClient(ArtyConfig("http://127.0.0.1:${server.localPort}", KEY)) }, { 0L }, scope)
    private val row = SettingsViewModel.rowStep(0)

    @AfterTest
    fun stop() {
        isAnswerDue.countDown()
        server.close()
        answering.join()
    }

    private fun answer(caller: Socket) {
        val lines = caller.getInputStream().bufferedReader()
        val (method, path) = lines.readLine().split(" ")
        val length = generateSequence(lines::readLine).takeWhile { it.isNotEmpty() }.toList()
            .firstOrNull { it.startsWith("Content-Length:", ignoreCase = true) }?.substringAfter(":")?.trim()?.toInt() ?: 0
        val sent = CharArray(length).also { letters -> repeat(length) { letters[it] = lines.read().toChar() } }.concatToString()
        val (status, reply) = when {
            path.startsWith("/v1/identity") -> 200 to """{"proofs":["${ArtyClient.identityProof(KEY, path.substringAfter("nonce="))}"]}"""
            method == "GET" -> 200 to listing(path)
            else -> changed(JSONObject(sent).toMap())
        }
        caller.getOutputStream().write("HTTP/1.1 $status Told\r\nContent-Length: ${reply.length}\r\nConnection: close\r\n\r\n$reply".toByteArray())
    }

    private fun listing(path: String): String {
        looks += path
        return if ("online-models" in path) """{"providers":[{"id":"mist","name":"Mist","models":[{"model":"big","label":"Big one","trusted":$isTrusted}$secondModel]}]}"""
        else """{"switched_on":true,"models":[{"name":"big","label":"Big one"}],"runtimes":[{"id":"fast","name":"Fast"}]}"""
    }

    private fun changed(sent: Map<String, Any>): Pair<Int, String> {
        changes += sent
        isAnswerDue.await()
        val asksFirst = sent["trusted"] == true || sent["action"] == "install"
        return when {
            asksFirst && sent["agreed"] != CODE -> 409 to """{"error":{"message":"Really?","type":"needs_approval","agree":"$CODE"}}"""
            sent["trusted"] == true && sent["owner_key"] != KEY -> 403 to """{"error":{"message":"Wrong key."},"type":"needs_key"}"""
            else -> 200 to "{}".also { if ("trusted" in sent) isTrusted = sent["trusted"] == true }
        }
    }

    private fun waitFor(what: String, isThere: () -> Boolean) {
        val end = System.nanoTime() + LONGEST_WAIT_NS
        while (!isThere()) {
            assertTrue(System.nanoTime() < end, "waited in vain for $what")
            Thread.sleep(5)
        }
    }

    private fun trustPage() {
        settings.openTrust()
        waitFor("the online models") { settings.onlineModels != null && !settings.isLoading }
    }

    private fun runtimesPage(model: String) {
        settings.openExtras(model)
        waitFor("the runtimes") { settings.extras != null && !settings.isLoading }
    }

    @Test
    fun `trusting a model asks, needs the typed key and then shows the new state`() {
        trustPage()
        settings.trust(settings.onlineModels!!.single(), true)
        waitFor("the question") { settings.steps[row] == SettingsStep.AskYes(listOf("Really?"), agree = CODE) }
        settings.sayYes(row, "wrong")
        waitFor("the word about the key") { settings.steps[row] == SettingsStep.AskYes(listOf("Really?"), "Wrong key.", CODE) }
        assertEquals(false, settings.onlineModels!!.single().isTrusted)
        settings.sayYes(row, KEY)
        waitFor("the trust") { settings.onlineModels?.single()?.isTrusted == true }
        assertEquals("Trusted.", settings.said)
        assertEquals(emptyMap(), settings.steps)
    }

    @Test
    fun `taking the trust back is one tap`() {
        isTrusted = true
        trustPage()
        settings.trust(settings.onlineModels!!.single(), false)
        waitFor("the end of the trust") { settings.onlineModels?.single()?.isTrusted == false }
        assertEquals("Not trusted any more.", settings.said)
        assertEquals(1, changes.size)
    }

    @Test
    fun `a question that comes after leaving the page and coming back can still be answered with yes`() {
        trustPage()
        isAnswerDue = CountDownLatch(1)
        settings.trust(settings.onlineModels!!.single(), true)
        waitFor("the change on its way") { changes.size == 1 }
        settings.openHome()
        settings.openTrust()
        isAnswerDue.countDown()
        waitFor("the question on the page that opened again") { settings.steps[row] is SettingsStep.AskYes && settings.onlineModels != null }
        settings.sayYes(row, KEY)
        waitFor("the trust") { settings.onlineModels?.single()?.isTrusted == true }
        assertEquals(listOf<Any?>(null, CODE), changes.map { it["agreed"] })
    }

    @Test
    fun `a question stands under its own row only`() {
        secondModel = """,{"model":"small"}"""
        trustPage()
        settings.trust(settings.onlineModels!![1], true)
        waitFor("the question") { settings.steps.isNotEmpty() }
        assertEquals(setOf(SettingsViewModel.rowStep(1)), settings.steps.keys)
        assertEquals("small", changes.single()["model"])
        val places = (0..50).map(SettingsViewModel::rowStep) + SettingsViewModel.SAVE + SettingsViewModel.NORMAL
        assertEquals(places.size, places.toSet().size)
    }

    @Test
    fun `a question about trust stays with its model when the list changed`() {
        secondModel = """,{"model":"small"}"""
        trustPage()
        isAnswerDue = CountDownLatch(1)
        settings.trust(settings.onlineModels!![1], true)
        waitFor("the change on its way") { changes.size == 1 }
        secondModel = """,{"model":"new"},{"model":"small"}"""
        settings.openTrust()
        isAnswerDue.countDown()
        waitFor("the question") { settings.steps.isNotEmpty() && !settings.isLoading }
        assertEquals(setOf(SettingsViewModel.rowStep(2)), settings.steps.keys)
    }

    @Test
    fun `an install waits for a yes, and a no installs nothing`() {
        runtimesPage("")
        settings.installRuntime(settings.extras!!.runtimes.single())
        waitFor("the question") { settings.steps[row] is SettingsStep.AskYes }
        settings.sayNo(row)
        assertNull(settings.steps[row])
        settings.installRuntime(settings.extras!!.runtimes.single())
        waitFor("the question again") { settings.steps[row] is SettingsStep.AskYes }
        assertEquals(listOf<Any?>(null, null), changes.map { it["agreed"] })
        settings.sayYes(row, "")
        waitFor("the list after the install") { looks.size == 2 && settings.extras != null }
        assertEquals(mapOf<String, Any>("action" to "install", "id" to "fast", "agreed" to CODE), changes.last())
    }

    @Test
    fun `a model moves to a runtime and back, and stays picked`() {
        runtimesPage("big")
        settings.useRuntime(settings.extras!!.runtimes.single(), "big", "Big one")
        waitFor("the list after the move") { looks.size == 2 && settings.extras != null }
        assertEquals("Big one runs on Fast from its next start.", settings.said)
        settings.useNormalRuntime("big", "Big one")
        waitFor("the list after the way back") { looks.size == 3 && settings.extras != null }
        assertEquals("Big one runs on the normal runtime from its next start.", settings.said)
        assertEquals(setOf("/v1/engine/extra-runtimes?model=big"), looks.toSet())
        assertEquals(SettingsPlace.Extras("big"), settings.place)
    }

    @Test
    fun `a change of these pages that was just being sent points to its page, not to Earlier changes`() {
        trustPage()
        settings.typed()
        settings.trust(settings.onlineModels!!.single(), false)
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertEquals("${SettingsPages.DROPPED_WHILE_AWAY} ${SettingsPages.WAS_BEING_SENT_THERE}", settings.dropped)
    }

    @Test
    fun `the pages stand under Arty's settings, with a question before trust and before an install`() {
        val home = File("src/main/kotlin/app/arty/ui/SettingsScreen.kt").readText()
        for (part in listOf(
            "ArtyQuietButton(onClick = settings::openTrust,", "ArtyQuietButton(onClick = { settings.openExtras() },",
            "settings.onlineModels?.let { TrustPage(it, settings) }", "settings.extras?.let { ExtraRuntimesPage(it, place.model, settings) }",
        )) assertTrue(part in home, part)
        val pages = File("src/main/kotlin/app/arty/ui/SettingsModelPages.kt").readText()
        for (part in listOf(
            "model.isTrusted, { settings.trust(model, it) }", "StepAnswer(settings, SettingsViewModel.rowStep(row))", "InstallAnswer(settings, SettingsViewModel.rowStep(row))",
            "enabled = listing.canInstall(runtime) && !settings.isSending", "enabled = listing.canUse(runtime, model) && !settings.isSending",
            "onClick = { settings.sayYes(id, \"\") }", "onClick = { settings.sayNo(id) }", "settings.checkExtras(model)", "StepAnswer(settings, SettingsViewModel.NORMAL)",
        )) assertTrue(part in pages, part)
        val question = pages.substringAfter("internal fun PlainAnswer(").substringBefore("\n}\n")
        assertTrue("asked.sentences.forEach { AlertLine(it) }" in question.substringBefore("settings.sayYes("))
    }

    private companion object {
        const val KEY = "arty-own-key"
        const val CODE = "c0de"
        const val LONGEST_WAIT_NS = 10_000_000_000L
    }
}
