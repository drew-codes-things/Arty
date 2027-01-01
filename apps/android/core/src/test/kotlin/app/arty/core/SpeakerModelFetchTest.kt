package app.arty.core

import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import java.io.IOException
import java.net.InetSocketAddress
import java.security.MessageDigest
import kotlin.io.path.createTempDirectory
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SpeakerModelFetchTest {
    private val model = ByteArray(300_000) { (it % 249).toByte() }
    private val sum = sumOf(model)
    private val folder = createTempDirectory("model").toFile()
    private val file = VoiceModelFile(folder.resolve("voice-id"), sum, model.size.toLong())
    private val asked = mutableListOf<Pair<String?, String?>>()
    private lateinit var server: HttpServer
    private var answer: (HttpExchange) -> Unit = ::sendAll

    private fun sumOf(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    @BeforeTest
    fun start() {
        server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/v1/identity") { exchange ->
            val proof = ArtyClient.identityProof("test-key", exchange.requestURI.query.removePrefix("nonce="))
            exchange.send(200, """{"proofs":["$proof"]}""".toByteArray())
        }
        server.createContext("/v1/voice/speaker-model") { exchange ->
            asked += exchange.requestHeaders.getFirst("Range") to exchange.requestHeaders.getFirst("If-Range")
            assertEquals("Bearer test-key", exchange.requestHeaders.getFirst("Authorization"))
            answer(exchange)
        }
        server.start()
    }

    @AfterTest
    fun stop() {
        server.stop(0)
        folder.deleteRecursively()
    }

    private fun HttpExchange.send(status: Int, bytes: ByteArray, mark: String? = null, promised: Int = bytes.size) {
        mark?.let { responseHeaders.add("ETag", "\"$it\"") }
        sendResponseHeaders(status, promised.toLong())
        responseBody.write(bytes)
        close()
    }

    private fun sendAll(exchange: HttpExchange) = exchange.send(200, model, sum)

    private fun sendTheRest(exchange: HttpExchange) {
        val from = exchange.requestHeaders.getFirst("Range").removePrefix("bytes=").removeSuffix("-").toInt()
        exchange.send(206, model.copyOfRange(from, model.size), sum)
    }

    private fun fetch(goesOn: () -> Boolean = { true }, tell: (Long) -> Unit = {}): String? =
        file.fetch(goesOn, tell) { ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}", "test-key")).speakerModel(it) }

    private fun nothingIsKept() = assertEquals(emptyList(), folder.resolve("voice-id").list()!!.toList())

    @Test
    fun `the model comes whole, tells how far it is, and is kept only under its own name`() {
        val told = mutableListOf<Long>()
        assertNull(fetch { told += it })
        assertContentEquals(model, file.file.readBytes())
        assertEquals(listOf(file.file.name), folder.resolve("voice-id").list()!!.toList())
        assertEquals(told.sorted(), told)
        assertEquals(0L to model.size.toLong(), told.first() to told.last())
        assertEquals(listOf<Pair<String?, String?>>(null to null), asked)
    }

    @Test
    fun `a download that was stopped goes on where it was`() {
        var written = 0L
        assertFailsWith<ArtyException> { fetch({ written < 100_000 }) { written = it } }
        assertFalse(file.isHere)
        answer = ::sendTheRest
        assertNull(fetch())
        assertContentEquals(model, file.file.readBytes())
        assertEquals("bytes=$written-" to "\"$sum\"", asked.last())
    }

    @Test
    fun `a line that drops leaves no model, and the next try completes it`() {
        answer = { exchange ->
            exchange.responseHeaders.add("ETag", "\"$sum\"")
            exchange.sendResponseHeaders(200, model.size.toLong())
            exchange.responseBody.write(model, 0, 200_000)
            exchange.responseBody.flush()
            exchange.close()
        }
        val first = runCatching { fetch() }
        assertTrue(first.exceptionOrNull() is ArtyException || first.getOrNull() == OwnVoiceWords.BROKE_OFF, "$first")
        assertFalse(file.isHere)
        answer = { if (it.requestHeaders.containsKey("Range")) sendTheRest(it) else sendAll(it) }
        assertNull(fetch())
        assertContentEquals(model, file.file.readBytes())
    }

    @Test
    fun `an answer that starts over replaces what was there`() {
        var written = 0L
        assertFailsWith<ArtyException> { fetch({ written < 100_000 }) { written = it } }
        assertNull(fetch())
        assertContentEquals(model, file.file.readBytes())
    }

    @Test
    fun `right size and mark but other bytes are thrown away`() {
        answer = { it.send(200, ByteArray(model.size), sum) }
        assertEquals(OwnVoiceWords.WRONG_FILE, fetch())
        nothingIsKept()
    }

    @Test
    fun `another model is refused before it is fetched`() {
        val wrong = listOf<(HttpExchange) -> Unit>({ it.send(200, model, sumOf(ByteArray(1))) }, { it.send(200, model) }, { it.send(200, model + 1, sum) })
        for (sent in wrong) {
            answer = sent
            assertEquals(OwnVoiceWords.ANOTHER_MODEL_THERE, assertFailsWith<ArtyException> { fetch() }.message)
            assertFalse(file.isHere)
        }
    }

    @Test
    fun `an Arty without a model and an older Arty are told apart`() {
        val answers = mapOf(
            "There is no voice model on this Arty. Set VOICE_ID_MODEL." to OwnVoiceWords.NONE_THERE,
            "not found" to OwnVoiceWords.OLDER_ARTY,
        )
        for ((said, words) in answers) {
            answer = { it.send(404, """{"error":{"message":"$said"}}""".toByteArray()) }
            assertEquals(words, assertFailsWith<ArtyException> { fetch() }.message)
        }
        answer = { it.send(403, """{"error":{"message":"only the owner's own app"}}""".toByteArray()) }
        assertEquals("only the owner's own app", assertFailsWith<ArtyException> { fetch() }.message)
    }

    @Test
    fun `without room for the rest of the model nothing is asked for`() {
        val part = folder.resolve("voice-id/${SpeakerModelCard.FILE}.part")
        for ((free, kept, words) in listOf(Triple(model.size - 1L, 0, OwnVoiceWords.NO_SPACE), Triple(99_999L, 200_000, OwnVoiceWords.NO_SPACE), Triple(100_000L, 200_000, null))) {
            asked.clear()
            answer = ::sendTheRest
            part.parentFile.mkdirs()
            part.writeBytes(model.copyOf(kept))
            val tight = VoiceModelFile(folder.resolve("voice-id"), sum, model.size.toLong()) { free }
            assertEquals(words, tight.fetch({ true }, {}) { ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}", "test-key")).speakerModel(it) })
            assertEquals(if (words == null) 1 else 0, asked.size)
        }
    }

    @Test
    fun `never more is written than the model holds`() {
        val part = folder.resolve("some.part")
        VoiceModelDownload(part, 100, sum, { true }, {}).use { download ->
            download.write(ByteArray(100))
            assertFailsWith<IOException> { download.write(1) }
        }
        assertEquals(100, part.length())
    }

    @Test
    fun `deleting takes the model and a half fetched one, and it can be fetched again`() {
        assertNull(fetch())
        file.delete()
        assertFalse(file.isHere)
        var written = 0L
        assertFailsWith<ArtyException> { fetch({ written < 100_000 }) { written = it } }
        file.delete()
        nothingIsKept()
        assertNull(fetch())
        assertTrue(file.isHere)
    }
}
