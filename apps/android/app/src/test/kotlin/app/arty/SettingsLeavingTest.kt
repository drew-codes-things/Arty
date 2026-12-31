package app.arty

import android.app.Application
import app.arty.core.ArtyClient
import app.arty.core.ArtyConfig
import app.arty.core.ConnectionsDraft
import app.arty.core.SettingsPages
import app.arty.core.TextDraft
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import kotlin.concurrent.thread
import kotlin.coroutines.CoroutineContext
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SettingsLeavingTest {
    private val overview = """{"groups":[{"id":"rules","label":"Rules"}],"can_change":true}"""
    private val group = """{"group":"rules","label":"Rules","revision":"r1","can_change":true,"styles":["chat"],"reply_limit_fields":["max_tokens"],
        "settings":[{"name":"names","kind":"names","value":["a"]},{"name":"providers","kind":"connections","value":{}}]}"""
    private val keysUsed = CopyOnWriteArrayList<String>()
    private val server = ServerSocket(0, 0, InetAddress.getByName("127.0.0.1"))
    private val mainWork = LinkedBlockingQueue<Runnable>()
    private val mainThread = object : CoroutineDispatcher() {
        override fun dispatch(context: CoroutineContext, block: Runnable) = mainWork.put(block)
    }
    private val scope = CoroutineScope(SupervisorJob() + mainThread)
    private val savesSeen = AtomicInteger()
    private var isSaveDue = CountDownLatch(0)
    @Volatile private var answerToSave = "200 OK" to group
    private var nowMs = 0L

    @BeforeTest
    fun startServer() {
        thread(isDaemon = true) {
            try {
                while (true) server.accept().let { caller -> thread(isDaemon = true) { caller.use(::answer) } }
            } catch (_: SocketException) {
                return@thread
            }
        }
    }

    @AfterTest
    fun stopServer() {
        isSaveDue.countDown()
        server.close()
    }

    private fun answer(caller: Socket) {
        val request = caller.getInputStream().bufferedReader().lineSequence().takeWhile { it.isNotEmpty() }.toList()
        val path = request.first().split(" ")[1]
        val key = request.firstOrNull { it.startsWith("Authorization: Bearer ") }?.substringAfter("Bearer ")
        if (key != null) keysUsed += key
        if (request.first().startsWith("PUT ")) {
            savesSeen.incrementAndGet()
            isSaveDue.await()
        }
        val (status, body) = when {
            path.startsWith("/v1/identity") -> "200 OK" to proofs(path.substringAfter("nonce="))
            request.first().startsWith("PUT ") -> answerToSave
            key != OWN_KEY -> "403 Forbidden" to """{"error":{"message":"This needs Arty's own key."}}"""
            path.endsWith("/rules") -> "200 OK" to group
            else -> "200 OK" to overview
        }
        val head = "HTTP/1.1 $status\r\nContent-Length: ${body.toByteArray().size}\r\nConnection: close\r\n\r\n"
        caller.getOutputStream().write((head + body).toByteArray())
    }

    private fun proofs(nonce: String): String {
        val each = listOf(DEVICE_KEY, OWN_KEY).joinToString(",") { key ->
            val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key.toByteArray(), "HmacSHA256")) }
            "\"${mac.doFinal("arty-identity:$nonce".toByteArray()).joinToString("") { "%02x".format(it) }}\""
        }
        return """{"proofs":[$each]}"""
    }

    private fun waitFor(what: String, isThere: () -> Boolean) {
        val end = System.nanoTime() + LONGEST_WAIT_NS
        while (!isThere()) {
            assertTrue(System.nanoTime() < end, "waited in vain for $what")
            mainWork.poll(LOOK_AGAIN_MS, TimeUnit.MILLISECONDS)?.run()
        }
    }

    private fun openedWithTheOwnKey(): SettingsViewModel {
        val client = { ArtyClient(ArtyConfig("http://127.0.0.1:${server.localPort}", DEVICE_KEY)) }
        val settings = SettingsViewModel(Application(), client, { nowMs }, scope)
        settings.show()
        waitFor("the question for the key") { settings.needsKey && !settings.isLoading }
        settings.useKey(OWN_KEY)
        waitFor("the settings") { settings.overview != null && !settings.isLoading }
        return settings
    }

    private fun withSomethingTyped(): SettingsViewModel = openedWithTheOwnKey().also { settings ->
        settings.openGroup("rules", "Rules")
        waitFor("the page") { settings.group != null && !settings.isLoading }
        settings.addConnection("providers")
        val card = (settings.drafts.getValue("providers") as ConnectionsDraft).cards.single()
        settings.changeCard("providers", card.copy(key = "a-service-key", headers = "X-Team: home"))
        settings.change("names", TextDraft("typed"))
    }

    private fun assertEverythingIsGone(settings: SettingsViewModel) {
        assertNull(settings.group)
        assertEquals(emptyMap(), settings.drafts)
        assertEquals(SettingsPlace.Home, settings.place)
        assertNull(settings.overview)
        keysUsed.clear()
        settings.openHome()
        waitFor("the question for the key") { settings.needsKey && !settings.isLoading }
        assertEquals(setOf(DEVICE_KEY), keysUsed.toSet())
    }

    @Test
    fun `the key and what was typed are gone after leaving the page`() {
        val settings = withSomethingTyped()
        settings.leave()
        assertNull(settings.dropped)
        assertEverythingIsGone(settings)
    }

    @Test
    fun `they are gone when Arty leaves the front or the screen locks, and the page says so`() {
        val settings = withSomethingTyped()
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertEverythingIsGone(settings)
        assertEquals(SettingsPages.DROPPED_WHILE_AWAY, settings.dropped)
        assertEquals(1, settings.timesDropped)
    }

    @Test
    fun `an accepted key alone is gone when Arty leaves the front, with nothing typed since`() {
        val settings = openedWithTheOwnKey()
        assertTrue(settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY))
        assertEverythingIsGone(settings)
    }

    private fun withAChangeOnItsWay(): SettingsViewModel {
        val settings = openedWithTheOwnKey()
        settings.openGroup("rules", "Rules")
        waitFor("the page") { settings.group != null && !settings.isLoading }
        settings.change("names", TextDraft("typed"))
        isSaveDue = CountDownLatch(1)
        settings.save()
        waitFor("the change on its way") { savesSeen.get() == 1 }
        return settings
    }

    @Test
    fun `a change that was just being sent is named, as nobody saw its answer`() {
        val settings = withAChangeOnItsWay()
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertEquals("${SettingsPages.DROPPED_WHILE_AWAY} ${SettingsPages.WAS_BEING_SENT}", settings.dropped)
    }

    @Test
    fun `leaving the settings while a change is being sent says so at once, and says nothing otherwise`() {
        assertEquals<Any?>(SettingsPages.WAS_BEING_SENT, withAChangeOnItsWay().leave())
        isSaveDue.countDown()
        assertEquals<Any?>(null, openedWithTheOwnKey().leave())
        assertTrue("settings.leave()?.let(onNotice)" in File("src/main/kotlin/app/arty/ui/SettingsScreen.kt").readText())
    }

    private fun openedAgainBeforeTheAnswer(answer: Pair<String, String>): SettingsViewModel {
        answerToSave = answer
        val settings = withAChangeOnItsWay()
        settings.openHome()
        settings.openGroup("rules", "Rules")
        waitFor("the page again") { settings.group != null && !settings.isLoading }
        isSaveDue.countDown()
        waitFor("the answer") { !settings.isSending }
        return settings
    }

    @Test
    fun `a refusal is told on the same page too, when it was left and opened again meanwhile`() {
        val problems = openedAgainBeforeTheAnswer("400 Bad Request" to """{"problems":{"names":"Too many names."}}""")
        assertEquals<Any?>("About the change on the page you left: Too many names.", problems.said)
        assertEquals(emptyMap(), problems.placed.fields)
    }

    @Test
    fun `a question for a yes is told there as well, and is not put to the page opened anew`() {
        val asked = """{"error":{"message":"m"},"type":"needs_yes","asks":[{"setting":"names","sentence":"One."}]}"""
        val settings = openedAgainBeforeTheAnswer("409 Conflict" to asked)
        assertEquals<Any?>(SettingsPages.NEEDS_YES_THERE, settings.said)
        assertEquals(emptyMap(), settings.steps)
    }

    @Test
    fun `a change that worked is told and shown on the page opened again`() {
        val settings = openedAgainBeforeTheAnswer("200 OK" to group.replace("r1", "r2"))
        assertEquals<Any?>(SettingsPages.SAVED, settings.said)
        assertEquals("r2", settings.group?.revision)
    }

    private fun watchBriefly(settings: SettingsViewModel) = runBlocking { withTimeoutOrNull(BRIEFLY_MS) { settings.dropWhenUntouched() } }

    @Test
    fun `they are gone after two minutes without a touch, and not before`() {
        val settings = withSomethingTyped()
        nowMs += 119_990
        settings.touched()
        nowMs += 119_990
        assertNull(settings.dropped)
        assertNotNull(settings.group)
        nowMs += 10
        watchBriefly(settings)
        assertEquals(SettingsPages.DROPPED_UNTOUCHED, settings.dropped)
        assertEverythingIsGone(settings)
    }

    @Test
    fun `a touch starts the two minutes again`() {
        val settings = withSomethingTyped()
        nowMs += 119_000
        settings.touched()
        nowMs += 119_000
        watchBriefly(settings)
        assertNull(settings.dropped)
        assertEquals(TextDraft("typed"), settings.drafts["names"])
    }

    @Test
    fun `a key that is only half typed counts as well, and nothing typed is no reason to say anything`() {
        val settings = SettingsViewModel(Application(), { ArtyClient(ArtyConfig("", "")) }, { nowMs }, scope)
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertNull(settings.dropped)
        assertEquals(0, settings.timesDropped)
        settings.typed()
        settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
        assertEquals(SettingsPages.DROPPED_WHILE_AWAY, settings.dropped)
        assertEquals(1, settings.timesDropped)
    }

    private companion object {
        const val DEVICE_KEY = "a-device-key"
        const val OWN_KEY = "arty-own-key"
        const val LONGEST_WAIT_NS = 60_000_000_000L
        const val LOOK_AGAIN_MS = 5L
        const val BRIEFLY_MS = 200L
    }
}
