package app.arty.core

import java.io.ByteArrayOutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class KeyOnTheWireTest {
    private val asked = CopyOnWriteArrayList<String>()
    private val connections = AtomicInteger()
    private var staysOpen = true
    @Volatile private var provenKey = KEY
    private val server = ServerSocket(0, 0, InetAddress.getByName("127.0.0.1"))
    private val accepting = thread {
        while (true) {
            val caller = try {
                server.accept()
            } catch (closed: SocketException) {
                break
            }
            connections.incrementAndGet()
            thread(isDaemon = true) { caller.use(::answerUntilReused) }
        }
    }

    @AfterTest
    fun stop() {
        server.close()
        accepting.join()
    }

    private fun answerUntilReused(caller: Socket) {
        val lines = caller.getInputStream().bufferedReader()
        var isReused = false
        while (true) {
            val path = (lines.readLine() ?: return).split(" ")[1]
            val headers = generateSequence(lines::readLine).takeWhile { it.isNotEmpty() }.toList()
            asked += path.substringBefore('?')
            val hasKey = headers.any { it.startsWith("Authorization:", ignoreCase = true) }
            if (isReused && hasKey) return
            isReused = true
            val isLast = !staysOpen || headers.any { it.equals("Connection: close", ignoreCase = true) }
            val reply = """{"proofs":["${ArtyClient.identityProof(provenKey, path.substringAfter("nonce=", ""))}"],"entities":[]}"""
            val end = if (isLast) "Connection: close\r\n" else ""
            caller.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Length: ${reply.length}\r\n$end\r\n$reply".toByteArray())
            if (isLast) return
        }
    }

    private fun client(networkNow: () -> Any? = { null }) = ArtyClient(ArtyConfig("http://127.0.0.1:${server.localPort}", KEY), networkNow = networkNow)

    @Test
    fun `a GET cut on a connection that stayed open is not sent again with the key and no new proof`() {
        val arty = client()
        repeat(2) { arty.memory() }
        assertEquals(listOf("/v1/identity", "/v1/memory", "/v1/memory"), asked)
        assertEquals(asked.size, connections.get())
    }

    @Test
    fun `a file or picture leaves only after its own connection was made on the proven network`() {
        staysOpen = false
        val steps = listOf<(ArtyClient) -> Unit>(
            { it.upload("a.txt", "text/plain", 1, "a".byteInputStream()) },
            { it.download("/arty-files/a/b/c.txt", ByteArrayOutputStream()) },
            { it.pictureImage("p1", ByteArrayOutputStream()) },
        )
        for (step in steps) {
            asked.clear()
            connections.set(0)
            val arty = client { if (hasSecondConnection()) "cafe" else "home" }
            assertTrue(assertFailsWith<ArtyException> { step(arty) }.neverSent)
            assertEquals(listOf("/v1/identity"), asked)
        }
    }

    @Test
    fun `nothing leaves when an address or header is so long that Android would send its start while connecting`() {
        val home = ArtyConfig("http://127.0.0.1:${server.localPort}", KEY)
        val long = "x".repeat(8_000)
        val upload = { arty: ArtyClient, mime: String -> arty.upload("a.txt", mime, 1, "a".byteInputStream()) }
        val steps = mapOf<String, () -> Unit>(
            "type" to { upload(ArtyClient(home), "text/$long") },
            "address" to { upload(ArtyClient(home.copy(baseUrl = "${home.baseUrl}/$long")), "text/plain") },
            "Access secret" to { upload(ArtyClient(home.copy(accessClientId = "id", accessClientSecret = long)), "text/plain") },
            "key" to { upload(ArtyClient(home.copy(apiKey = long)).also { provenKey = long }, "text/plain") },
        )
        for ((what, step) in steps) {
            asked.clear()
            provenKey = KEY
            val refused = assertFailsWith<ArtyException>(what) { step() }
            assertEquals(KnownNetworks.TOO_LONG to true, refused.message to refused.neverSent, what)
            assertTrue(asked.single().endsWith("/v1/identity"), what)
        }
    }

    private fun hasSecondConnection(): Boolean {
        val end = System.nanoTime() + LONGEST_ACCEPT_NS
        while (connections.get() < 2 && System.nanoTime() < end) Thread.sleep(5)
        return connections.get() >= 2
    }

    private companion object {
        const val KEY = "test-key"
        const val LONGEST_ACCEPT_NS = 400_000_000L
    }
}
