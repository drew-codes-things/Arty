package app.arty.core

import com.sun.net.httpserver.HttpServer
import org.json.JSONObject
import java.net.InetSocketAddress
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import kotlin.test.AfterTest
import kotlin.test.BeforeTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Runs the client against a tiny local HTTP server that records requests and replies with canned JSON. */
class ArtyClientTest {
    private data class Seen(val method: String, val path: String, val headers: Map<String, String>, val body: String)

    private lateinit var server: HttpServer
    private val seen = mutableListOf<Seen>()
    private val routes = mutableMapOf<String, Pair<Int, String>>()
    private val slowRoutes = mutableMapOf<String, Long>()
    private val identityNonces = mutableListOf<String>()
    private val identityHeaders = mutableListOf<Map<String, String>>()
    private var identityKeys = listOf("other-key", "test-key")
    private var identityStatus = 200
    private var whileProving: () -> Unit = {}
    private val hangUps = mutableSetOf<String>()

    private val client get() = ArtyClient(
        ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key", "access-id", "access-secret"),
    )

    @BeforeTest
    fun start() {
        server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") { exchange ->
            val headers = exchange.requestHeaders.entries.associate { it.key.lowercase() to it.value.first() }
            if (headers["connection"] == "close") exchange.responseHeaders.add("Connection", "close")
            if (exchange.requestURI.path == "/v1/identity") {
                assertNull(headers["authorization"])
                val nonce = exchange.requestURI.query.removePrefix("nonce=")
                identityNonces += nonce
                identityHeaders += headers
                whileProving()
                val proofs = identityKeys.joinToString(",") { "\"${proofFor(it, nonce)}\"" }
                val bytes = """{"proofs":[$proofs]}""".toByteArray()
                exchange.sendResponseHeaders(identityStatus, bytes.size.toLong())
                exchange.responseBody.use { it.write(bytes) }
                return@createContext
            }
            routes["redirect ${exchange.requestURI}"]?.let { (status, location) ->
                exchange.responseHeaders.add("Location", location)
                exchange.sendResponseHeaders(status, -1)
                exchange.close()
                return@createContext
            }
            val body = exchange.requestBody.readBytes().decodeToString()
            seen += Seen(exchange.requestMethod, exchange.requestURI.toString(), headers, body)
            slowRoutes["${exchange.requestMethod} ${exchange.requestURI}"]?.let { Thread.sleep(it) }
            if ("${exchange.requestMethod} ${exchange.requestURI}" in hangUps) return@createContext exchange.close()
            val (status, reply) = routes["${exchange.requestMethod} ${exchange.requestURI}"] ?: (404 to """{"error":{"message":"not found"}}""")
            val bytes = reply.toByteArray()
            if (exchange.requestURI.path == "/v1/own-pc/frame") exchange.responseHeaders.add("X-Arty-Pc-Picture", "m1")
            exchange.sendResponseHeaders(status, if (status == 204) -1 else bytes.size.toLong())
            exchange.responseBody.use { if (status != 204) it.write(bytes) }
        }
        server.start()
    }

    @AfterTest
    fun stop() = server.stop(0)

    @Test
    fun `sends the API key and Cloudflare Access headers`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"Arty"},{"id":"arty/qwen2.5:3b","name":"Arty (qwen2.5:3b)"}]}"""
        val models = client.models()
        assertEquals(listOf("Arty", "Arty (qwen2.5:3b)"), models.map { it.name })
        val headers = seen.single().headers
        assertEquals("Bearer test-key", headers["authorization"])
        assertEquals("access-id", headers["cf-access-client-id"])
        assertEquals("access-secret", headers["cf-access-client-secret"])
    }

    @Test
    fun `the identity check never sends the Cloudflare Access secret to the unproven server`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[]}"""
        client.models()
        val asked = identityHeaders.single()
        assertNull(asked["cf-access-client-id"])
        assertNull(asked["cf-access-client-secret"])
    }

    @Test
    fun `a device key is proven by the brain keying its proof with the key's SHA-256`() {
        identityKeys = listOf("other-key", sha256Hex("test-key"))
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"Arty"}]}"""
        assertEquals(listOf("Arty"), client.models().map { it.name })
    }

    @Test
    fun `sharing the key with a web page over plain http first needs the brain to prove it knows the key`() {
        client.confirmBrainBeforeSharingKey()
        assertEquals(1, identityNonces.size)
        identityKeys = listOf("someone-elses-key")
        val error = assertFailsWith<ArtyException> { client.confirmBrainBeforeSharingKey() }
        assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, error.status)
    }

    @Test
    fun `an https brain needs no identity proof before a page is opened`() {
        ArtyClient(ArtyConfig("https://arty.example.com", "test-key")).confirmBrainBeforeSharingKey()
        assertTrue(identityNonces.isEmpty())
    }

    private fun sha256Hex(text: String): String =
        java.security.MessageDigest.getInstance("SHA-256").digest(text.toByteArray()).joinToString("") { "%02x".format(it) }

    @Test
    fun `reads each model's name and description`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"Arty","model":"qwen3:14b","description":"14.8B · all tools"},{"id":"arty/qwen2.5:7b"}]}"""
        val models = client.models()
        assertEquals(ModelOption("Arty", "Arty", "qwen3:14b", "14.8B · all tools"), models[0])
        assertEquals(ModelOption("arty/qwen2.5:7b", "arty/qwen2.5:7b"), models[1])
    }

    @Test
    fun `reads what the brain tells of a model's check-up, and nothing from a brain that tells none`() {
        routes["GET /v1/models?remote=1"] = 200 to
            """{"data":[{"id":"Arty","tier":"chat_only","tier_words":"chat only: it talks.","tier_label":"Chat only: too small for tools"},{"id":"a","tier_words":null},{"id":"b"}]}"""
        assertEquals(
            listOf("chat only: it talks." to "Chat only: too small for tools", "" to "", "" to ""), client.models().map { it.tierWords to it.tierLabel },
        )
    }

    @Test
    fun `a model the brain marks unavailable is read as unavailable`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"arty/remote/x","model":"remote/x","available":false},{"id":"Arty"}]}"""
        val models = client.models()
        assertEquals(false, models[0].available)
        assertEquals(true, models[1].available)
    }

    @Test
    fun `the voice is read and saved, and a sentence comes as sound`() {
        routes["GET /v1/speaking-voice"] = 200 to """{"voice":"british","default":"british","choices":["british","american"]}"""
        routes["PUT /v1/speaking-voice"] = 200 to """{"voice":"american","default":"british","choices":["british","american"]}"""
        routes["POST /v1/speech"] = 200 to "RIFF"
        assertEquals("british", client.speakingVoice().voice)
        assertEquals("american", client.saveSpeakingVoice("american").voice)
        val sound = client.speech("It is nine.", "a1")
        assertEquals("RIFF", sound.decodeToString())
        val sent = seen.filter { it.body.isNotEmpty() }.map { "${it.method} ${it.path}" to JSONObject(it.body).toMap() }
        assertEquals(listOf("PUT /v1/speaking-voice" to mapOf("voice" to "american"), "POST /v1/speech" to mapOf("text" to "It is nine.", "answer" to "a1")), sent)
    }

    @Test
    fun `memory facts are added, edited and deleted through the brain's memory routes`() {
        routes["POST /v1/memory/add"] = 201 to """{"entity":"Rowan","fact":"Likes tea"}"""
        routes["POST /v1/memory/edit"] = 200 to """{"entity":"Rowan","fact":"Likes coffee"}"""
        routes["POST /v1/memory/delete"] = 200 to """{"entity":"Rowan","removed":"fact"}"""
        client.addMemory("Rowan", "Likes tea")
        client.editMemory("Rowan", "Likes tea", "Likes coffee")
        client.deleteMemory("Rowan", "Likes coffee")
        client.deleteMemory("Garden")
        val sent = seen.filter { it.path.startsWith("/v1/memory") }.map { "${it.method} ${it.path}" to JSONObject(it.body).toMap() }
        assertEquals(
            listOf(
                "POST /v1/memory/add" to mapOf("entity" to "Rowan", "fact" to "Likes tea"),
                "POST /v1/memory/edit" to mapOf("entity" to "Rowan", "old" to "Likes tea", "new" to "Likes coffee"),
                "POST /v1/memory/delete" to mapOf("entity" to "Rowan", "fact" to "Likes coffee"),
                "POST /v1/memory/delete" to mapOf("entity" to "Garden"),
            ),
            sent,
        )
    }

    @Test
    fun `the memory text is opened, saved, listed, shown and rolled back through the brain`() {
        routes["GET /v1/memory/text"] = 200 to """{"text":"## Rowan\n- Likes tea\n","version":"v1"}"""
        routes["PUT /v1/memory/text"] = 200 to """{"text":"## Rowan\n- Likes coffee\n","version":"v2","changed":true,"added":1,"removed":1,"saved_version":2}"""
        routes["GET /v1/memory/versions"] = 200 to """{"versions":[{"id":2,"time":1700000000.5,"source":"text","added":1,"removed":1,"facts":1},{"id":1,"time":1699999999,"source":"rollback","rolled_back_to":3,"facts":1}],"kept":100}"""
        routes["GET /v1/memory/versions/1"] = 200 to """{"version":{"id":1},"text":"## Rowan\n- Likes tea\n"}"""
        routes["POST /v1/memory/versions/1/rollback"] = 200 to """{"text":"## Rowan\n- Likes tea\n","version":"v3","changed":true,"added":1,"removed":1,"saved_version":3,"warning":"Not fully forgotten."}"""
        assertEquals(MemoryTextDoc("## Rowan\n- Likes tea\n", "v1"), client.memoryText())
        assertEquals(
            MemoryTextSave.Saved(MemoryTextDoc("## Rowan\n- Likes coffee\n", "v2"), true, 1, 1, 2, null),
            client.saveMemoryText("## Rowan\n- Likes coffee\n", "v1"),
        )
        assertEquals(
            listOf(MemoryVersion(2, 1700000000.5, "text", 1, 1, 1, null), MemoryVersion(1, 1699999999.0, "rollback", 0, 0, 1, 3)),
            client.memoryVersions(),
        )
        assertEquals("## Rowan\n- Likes tea\n", client.memoryVersionText(1))
        assertEquals("Not fully forgotten.", (client.rollbackMemory(1, "v2") as MemoryTextSave.Saved).warning)
        val sent = seen.filter { it.path.startsWith("/v1/memory") }
            .map { "${it.method} ${it.path}" to if (it.body.isEmpty()) emptyMap<String, Any?>() else JSONObject(it.body).toMap() }
        assertEquals(
            listOf(
                "GET /v1/memory/text" to emptyMap<String, Any?>(),
                "PUT /v1/memory/text" to mapOf("text" to "## Rowan\n- Likes coffee\n", "version" to "v1"),
                "GET /v1/memory/versions" to emptyMap<String, Any?>(),
                "GET /v1/memory/versions/1" to emptyMap<String, Any?>(),
                "POST /v1/memory/versions/1/rollback" to mapOf("version" to "v2"),
            ),
            sent,
        )
    }

    @Test
    fun `a stale memory text comes back with the latest text and unreadable lines with their numbers`() {
        routes["PUT /v1/memory/text"] = 409 to """{"error":{"message":"Arty's memory changed."},"text":"## Rowan\n","version":"v9"}"""
        assertEquals(MemoryTextSave.Stale("Arty's memory changed.", MemoryTextDoc("## Rowan\n", "v9")), client.saveMemoryText("## Rowan\n- x\n", "v1"))
        routes["PUT /v1/memory/text"] = 400 to """{"error":{"message":"Line 2: can't be read. Nothing was saved.","lines":[{"line":2,"problem":"can't be read"}]}}"""
        assertEquals(
            MemoryTextSave.Refused("Line 2: can't be read. Nothing was saved.", listOf(MemoryLineProblem(2, "can't be read"))),
            client.saveMemoryText("## Rowan\nnope\n", "v1"),
        )
        routes["PUT /v1/memory/text"] = 409 to """{"error":{"message":"This removes 3 of the 4 facts."},"confirm_large_delete":3,"facts":4}"""
        assertEquals(MemoryTextSave.ConfirmLargeDelete(3), client.saveMemoryText("", "v1"))
        client.saveMemoryText("", "v1", confirmLargeDelete = true)
        assertEquals(mapOf("text" to "", "version" to "v1", "confirm_large_delete" to true), JSONObject(seen.last().body).toMap())
        routes["PUT /v1/memory/text"] = 503 to """{"error":{"message":"Arty's memory store isn't answering."}}"""
        val error = assertFailsWith<ArtyException> { client.saveMemoryText("## Rowan\n", "v1") }
        assertEquals("Arty's memory store isn't answering.", error.message)
    }

    @Test
    fun `a refused memory change comes back as the brain's message`() {
        routes["POST /v1/memory/add"] = 400 to """{"error":{"message":"Arty doesn't keep passwords, keys, codes or card details in its memory."}}"""
        val error = assertFailsWith<ArtyException> { client.addMemory("Rowan", "my pin is 1234") }
        assertEquals("Arty doesn't keep passwords, keys, codes or card details in its memory.", error.message)
    }

    @Test
    fun `the brain's Arty Auto entry comes first in the models`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"Arty","model":"qwen3:14b"}],"auto":{"id":"auto","name":"Arty Auto","description":"Picks the model for each message"}}"""
        val models = client.models()
        assertEquals(ModelOption("auto", "Arty Auto", "", "Picks the model for each message"), models[0])
        assertEquals("Arty", models[1].id)
    }

    @Test
    fun `a job carries the model Arty Auto picked and the answer's numbers`() {
        routes["GET /v1/chat/jobs/job2"] = 200 to """{"status":"done","answer":"Fixed.","tools_used":["run_code"],"arty":{"model":"coder:9b","role":"code","auto":true,"context_window":16384,"steps":1,"usage":{"prompt_tokens":900,"completion_tokens":40,"context_tokens":940,"cached_tokens":800,"tokens_per_second":31.5}}}"""
        routes["GET /v1/chat/jobs/job3"] = 200 to """{"status":"running","arty":{"model":"looker:7b","role":"vision","auto":true,"context_window":24576}}"""
        routes["GET /v1/chat/jobs/job4"] = 200 to """{"status":"done","answer":"Hi","tools_used":[]}"""
        assertEquals(
            TurnReport("coder:9b", "code", true, 16384, 1, TurnUsage(900, 40, 940, 800, 31.5)),
            client.chatJob("job2").report,
        )
        assertEquals(TurnReport("looker:7b", "vision", true, 24576), client.chatJob("job3").report)
        assertNull(client.chatJob("job4").report)
    }

    @Test
    fun `each message goes with the second it was sent, and an unknown time is left off`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "book it for tomorrow", sentAtSeconds = 1_796_000_000L), ChatMessage("user", "yes")), "Arty")
        val sent = JSONObject(seen.first().body).getJSONArray("messages")
        assertEquals(1_796_000_000L, sent.getJSONObject(0).getLong("time"))
        assertFalse(sent.getJSONObject(1).has("time"))
    }

    @Test
    fun `a stored time in milliseconds becomes whole seconds and none is sent for no time`() {
        assertEquals(1_796_000_000L, sentSeconds(1_796_000_000_999L))
        assertNull(sentSeconds(0L))
    }

    @Test
    fun `starts a chat job with the history and model, then reads the answer`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        routes["GET /v1/chat/jobs/job1"] = 200 to """{"id":"job1","status":"done","answer":"Hi","tools_used":["research__web_search"]}"""
        val id = client.startChat(listOf(ChatMessage("user", "hello"), ChatMessage("assistant", "hey"), ChatMessage("user", "again")), "Arty")
        assertEquals("job1", id)
        val sent = JSONObject(seen.first().body)
        assertEquals("Arty", sent.getString("model"))
        assertEquals(3, sent.getJSONArray("messages").length())
        assertEquals("again", sent.getJSONArray("messages").getJSONObject(2).getString("content"))
        assertEquals("phone", sent.getString("client"))
        assertEquals("device_actions", sent.getJSONArray("features").getString(0))
        assertEquals("camera", sent.getJSONArray("features").getString(1))
        assertEquals("pictures", sent.getJSONArray("features").getString(2))
        assertTrue(sent.getBoolean("arty_named_model"))
        val job = client.chatJob(id)
        assertTrue(job.finished)
        assertEquals("Hi", job.answer)
        assertEquals(listOf("research__web_search"), job.toolsUsed)
    }

    @Test
    fun `working other apps is offered only when it is on, with the ticked apps`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        client.startChat(listOf(ChatMessage("user", "The steps are done.", isTyped = false)), "Arty", workApps = listOf("Notes", "org.example.notes"))
        val (off, on) = seen.map { JSONObject(it.body) }
        assertFalse(off.getJSONArray("features").toString().contains("screen_steps"))
        assertFalse(off.has("work_apps") || off.getJSONArray("messages").getJSONObject(0).has("not_typed"))
        assertTrue(on.getJSONArray("features").toString().contains("screen_steps"))
        assertEquals("""["Notes","org.example.notes"]""", on.getJSONArray("work_apps").toString())
        assertTrue(on.getJSONArray("messages").getJSONObject(0).getBoolean("not_typed"))
    }

    @Test
    fun `starts, feeds, keeps and stops the live camera`() {
        routes["GET /v1/live-camera"] = 200 to """{"enabled":true,"minutes":10,"can_look":true,"goes_online":false,"sessions":[]}"""
        routes["POST /v1/live-camera"] = 201 to """{"session":"s1","seconds_left":600}"""
        routes["POST /v1/live-camera/frame"] = 200 to """{"taken":true,"seconds_left":590,"said":"It boils."}"""
        routes["POST /v1/live-camera/alive"] = 200 to """{"seconds_left":580,"said":null}"""
        routes["POST /v1/live-camera/stop"] = 200 to """{"stopped":true}"""
        assertEquals(LiveCameraOffer(isEnabled = true, minutes = 10, canLook = true, goesOnline = false), client.liveCamera())
        assertEquals(LiveCameraStart("s1", 600), client.startLiveCamera("chat-1"))
        assertEquals(LiveCameraAnswer(590, "It boils.", isTaken = true), client.showLiveCamera("s1", "chat-1", byteArrayOf(-1, -40, -1)))
        assertEquals(LiveCameraAnswer(580, null, isTaken = false), client.keepLiveCamera("s1", "chat-1"))
        client.stopLiveCamera("s1", "chat-1")
        val sent = seen.drop(1).map { JSONObject(it.body).toMap() }
        val step = mapOf("session" to "s1", "chat_id" to "chat-1", "via" to "android")
        assertEquals(listOf(mapOf("agreed" to true, "chat_id" to "chat-1", "via" to "android"), step + ("picture" to "/9j/"), step, step), sent)
    }

    @Test
    fun `the brain says which models have no live camera and when it wants a picture again`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"Arty"},{"id":"solo/side","can_watch":false}]}"""
        assertEquals(listOf(true, false), client.models().map { it.canWatch })
        routes["POST /v1/live-camera/alive"] = 200 to """{"seconds_left":580,"said":null,"send_again":true}"""
        assertTrue(client.keepLiveCamera("s1", "chat-1").isWantedAgain)
    }

    @Test
    fun `Stop hangs up the picture that is on its way, and none leaves after it`() {
        val picture = "POST /v1/live-camera/frame"
        routes[picture] = 200 to """{"taken":true,"seconds_left":590}"""
        slowRoutes[picture] = 3_000
        val sending = LiveSending()
        val stopper = Thread {
            while (seen.isEmpty()) Thread.sleep(5)
            sending.end()
        }.apply { start() }
        val began = System.nanoTime()
        val cut = assertFailsWith<ArtyException> { client.showLiveCamera("s1", "chat-1", byteArrayOf(-1), sending) }
        stopper.join()
        assertEquals(0, cut.status)
        assertTrue(System.nanoTime() - began < 2_000_000_000L)
        assertFailsWith<ArtyException> { client.showLiveCamera("s1", "chat-1", byteArrayOf(-1), sending) }
        assertFailsWith<ArtyException> { client.keepLiveCamera("s1", "chat-1", sending) }
        assertEquals(1, seen.size)
    }

    @Test
    fun `a start whose end comes while the server proves itself does not leave`() {
        routes["POST /v1/live-camera"] = 201 to """{"session":"s1","seconds_left":600}"""
        val sending = LiveSending()
        whileProving = sending::end
        assertTrue(assertFailsWith<ArtyException> { client.startLiveCamera("chat-1", sending) }.neverSent)
        assertEquals(1, identityNonces.size)
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `a server that was swapped after the proof gets neither the key nor a start of the live camera`() {
        routes["GET /v1/memory"] = 200 to "{\"entities\":[]}"
        routes["GET /v1/live-camera"] = 200 to "{\"enabled\":true}"
        routes["POST /v1/live-camera"] = 201 to "{\"session\":\"s1\",\"seconds_left\":600}"
        for (first in listOf<(ArtyClient) -> Unit>({ it.liveCamera() }, { it.startLiveCamera("chat-1") })) {
            identityKeys = listOf("test-key")
            val sameClient = client
            sameClient.memory()
            seen.clear()
            identityKeys = listOf("someone-elses-key")
            assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, assertFailsWith<ArtyException> { first(sameClient) }.status)
            assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, assertFailsWith<ArtyException> { sameClient.memory() }.status)
            assertTrue(seen.isEmpty())
        }
    }

    @Test
    fun `on another network nothing leaves before a new proof, no picture and no key`() {
        routes["POST /v1/live-camera/frame"] = 200 to "{\"taken\":true,\"seconds_left\":590}"
        var network: Any? = "home"
        val moving = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), networkNow = { network })
        repeat(2) { moving.showLiveCamera("s1", "chat-1", byteArrayOf(-1)) }
        assertEquals(1, identityNonces.size)
        network = "cafe"
        moving.showLiveCamera("s1", "chat-1", byteArrayOf(-1))
        assertEquals(2, identityNonces.size)
        seen.clear()
        identityKeys = listOf("someone-elses-key")
        for (next in listOf("street", null, "home")) {
            network = next
            assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, assertFailsWith<ArtyException> { moving.showLiveCamera("s1", "chat-1", byteArrayOf(-1)) }.status)
        }
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `a network that changes while the server proves itself makes that proof worthless`() {
        routes["GET /v1/memory"] = 200 to "{\"entities\":[]}"
        var network = "home"
        val moving = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), networkNow = { network })
        whileProving = { network = "cafe" }
        assertTrue(assertFailsWith<ArtyException> { moving.memory() }.neverSent)
        assertTrue(seen.isEmpty())
        whileProving = {}
        moving.memory()
        assertEquals(2, identityNonces.size)
        assertEquals(1, seen.size)
    }

    @Test
    fun `the typed key of its own needs a new proof on another network too`() {
        routes["GET /v1/settings"] = 200 to "{}"
        identityKeys = listOf("owner")
        var network = "home"
        val keyed = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), networkNow = { network }).withKey("owner")
        keyed.settingsOverview()
        seen.clear()
        identityKeys = listOf("someone-elses-key")
        network = "cafe"
        assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, assertFailsWith<ArtyException> { keyed.settingsOverview() }.status)
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `a live request that the server cuts off is not sent a second time`() {
        val steps = mapOf<String, (ArtyClient) -> Unit>(
            "" to { it.startLiveCamera("chat-1") },
            "/frame" to { it.showLiveCamera("s1", "chat-1", byteArrayOf(-1)) },
            "/alive" to { it.keepLiveCamera("s1", "chat-1") },
            "/stop" to { it.stopLiveCamera("s1", "chat-1") },
        )
        for ((step, ask) in steps) {
            seen.clear()
            hangUps += "POST /v1/live-camera$step"
            assertFailsWith<ArtyException> { ask(client) }
            assertEquals(1, seen.size, step)
        }
    }

    @Test
    fun `words heard under the sign do not leave once the camera ended, others do`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        val words = listOf(ChatMessage("user", "what next?"))
        val sending = LiveSending()
        assertEquals("job1", client.startChat(words, "Arty", heardIn = sending))
        whileProving = sending::end
        assertTrue(assertFailsWith<ArtyException> { client.startChat(words, "Arty", heardIn = sending) }.neverSent)
        assertEquals(1, seen.size)
        assertEquals("job1", client.startChat(words, "Arty"))
    }

    @Test
    fun `a live camera answer without its parts is an error, never a session`() {
        routes["GET /v1/live-camera"] = 200 to "{}"
        routes["POST /v1/live-camera"] = 201 to "{}"
        routes["POST /v1/live-camera/alive"] = 200 to "{}"
        assertFalse(client.liveCamera().isEnabled)
        assertFailsWith<ArtyException> { client.startLiveCamera("chat-1") }
        routes["POST /v1/live-camera"] = 201 to """{"seconds_left":600}"""
        assertFailsWith<ArtyException> { client.startLiveCamera("chat-1") }
        assertFailsWith<ArtyException> { client.keepLiveCamera("s1", "chat-1") }
    }

    @Test
    fun `a chat names its live camera only when there is one`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "what next?")), "Arty", chatId = "chat-1", liveCamera = "s1")
        client.startChat(listOf(ChatMessage("user", "what next?")), "Arty", chatId = "chat-1")
        assertEquals("s1", JSONObject(seen[0].body).getString("live_camera"))
        assertFalse(JSONObject(seen[1].body).has("live_camera"))
    }

    @Test
    fun `follows, fetches, stops and deletes a picture`() {
        routes["GET /v1/pictures/p1"] = 200 to """{"id":"p1","state":"done","note":"","description":"a boat","made_by":"Drawn by Arty"}"""
        routes["GET /v1/pictures/p1/image"] = 200 to "shapes"
        routes["GET /v1/pictures/status"] = 200 to """{"available":false,"reason":"Nobody has set it up yet."}"""
        routes["POST /v1/pictures/p1/stop"] = 200 to """{"stopped":true}"""
        routes["DELETE /v1/pictures/p1"] = 200 to """{"ok":true}"""
        assertTrue(client.picture("p1").done)
        val image = java.io.ByteArrayOutputStream().also { client.pictureImage("p1", it) }
        assertEquals("shapes", image.toString())
        assertEquals("Nobody has set it up yet.", client.pictureStatus())
        client.stopPicture("p1")
        client.deletePicture("p1")
        assertEquals(listOf("POST", "DELETE"), seen.map { it.method }.takeLast(2))
    }

    @Test
    fun `asks the brain for the steps of a reply`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        assertTrue(JSONObject(seen.first().body).getBoolean("arty_steps"))
    }

    @Test
    fun `reads the steps from each poll of a job`() {
        routes["GET /v1/chat/jobs/a"] = 200 to
            """{"id":"a","status":"running","arty":{"timeline":{"steps":[{"id":1,"kind":"search","label":"Searching the web","state":"running","ms":null}],"ms":900}}}"""
        val job = client.chatJob("a")
        assertEquals(listOf("Searching the web"), job.timeline?.steps?.map { it.label })
        assertEquals(900L, job.timeline?.ms)
        assertNull(job.report)
    }

    @Test
    fun `a brain that sends no steps leaves a job as it was`() {
        routes["GET /v1/chat/jobs/a"] = 200 to """{"id":"a","status":"done","answer":"Hi","arty":{"model":"m","steps":2}}"""
        val job = client.chatJob("a")
        assertNull(job.timeline)
        assertEquals(2, job.report?.steps)
    }

    @Test
    fun `the steps are never sent back to the brain`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("assistant", "hi"), ChatMessage("user", "again")), "Arty")
        assertFalse(seen.first().body.contains("timeline"))
    }

    @Test
    fun `a running job is not finished (with its first sentences so far) and a failed one carries its error`() {
        routes["GET /v1/chat/jobs/a"] = 200 to """{"id":"a","status":"running","partial":"Paris is the capital."}"""
        routes["GET /v1/chat/jobs/b"] = 200 to """{"id":"b","status":"failed","error":"model crashed"}"""
        val running = client.chatJob("a")
        assertEquals(false, running.finished)
        assertEquals("Paris is the capital.", running.partial)
        val failed = client.chatJob("b")
        assertTrue(failed.finished)
        assertNull(failed.answer)
        assertEquals("model crashed", failed.error)
    }

    @Test
    fun `parses waiting tasks and posts decisions to the right path`() {
        routes["GET /v1/tasks?limit=50"] = 200 to """{"tasks":[
            {"id":4,"title":"Check feed","instructions":"x","status":"waiting","result":null,
             "waiting":{"kind":"user","message":"Please sign in"},"updated":1.5},
            {"id":3,"title":"Reminder","instructions":"y","status":"done","result":"ok","waiting":null,"updated":1.0}]}"""
        routes["POST /v1/tasks/4/done"] = 200 to """{"message":"Thanks, Arty is carrying on."}"""
        val tasks = client.tasks()
        assertEquals("user", tasks[0].waitingKind)
        assertEquals("Please sign in", tasks[0].waitingMessage)
        assertNull(tasks[1].waitingKind)
        assertEquals("Thanks, Arty is carrying on.", client.decideTask(4, "done"))
        assertEquals("android", JSONObject(seen.last().body).getString("via"))
        assertEquals(false, JSONObject(seen.last().body).has("card"))
        client.decideTask(4, "done", card = "0123456789abcdef")
        assertEquals("0123456789abcdef", JSONObject(seen.last().body).getString("card"))
    }

    @Test
    fun `schedules without a next run parse as null`() {
        routes["GET /v1/schedules"] = 200 to """{"schedules":[{"id":1,"title":"t","instructions":"i","description":"once","next_run":null,"enabled":0}]}"""
        val schedule = client.schedules().single()
        assertNull(schedule.nextRun)
        assertEquals(false, schedule.enabled)
    }

    @Test
    fun `reads memory entities`() {
        routes["GET /v1/memory"] = 200 to """{"entities":[{"name":"Alex","entityType":"person","observations":["likes Linux"]}],"relations":[]}"""
        val entity = client.memory().single()
        assertEquals("Alex", entity.name)
        assertEquals(listOf("likes Linux"), entity.observations)
    }

    @Test
    fun `uses the brain's own error message`() {
        routes["POST /v1/schedules"] = 400 to """{"error":{"message":"Couldn't schedule it: That time has already passed."}}"""
        val error = assertFailsWith<ArtyException> { client.createSchedule("x", "2020-01-01 10:00") }
        assertEquals(400, error.status)
        assertEquals("Couldn't schedule it: That time has already passed.", error.message)
    }

    @Test
    fun `explains a gateway error and an access block in plain words`() {
        routes["GET /v1/tasks?limit=50"] = 502 to "<html>Bad gateway</html>"
        assertTrue(assertFailsWith<ArtyException> { client.tasks() }.message!!.contains("may be off"))
        routes["GET /v1/memory"] = 403 to "<html>Forbidden</html>"
        assertTrue(assertFailsWith<ArtyException> { client.memory() }.message!!.contains("Access refused"))
    }

    @Test
    fun `an unreachable server is status 0`() {
        val port = server.address.port
        server.stop(0)
        val error = assertFailsWith<ArtyException> {
            ArtyClient(ArtyConfig("http://127.0.0.1:$port", "k"), connectTimeoutMs = 2000).models()
        }
        assertEquals(0, error.status)
        server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).also { it.start() }
    }

    @Test
    fun `uploads a file raw with its name and type`() {
        routes["POST /v1/files"] = 201 to """{"id":"f1","name":"my song.wav","mime":"audio/wav","kind":"audio","size":4}"""
        val attachment = client.upload("my song.wav", "audio/wav", 4, "RIFF".byteInputStream())
        assertEquals(Attachment("f1", "my song.wav", "audio/wav", "audio", 4), attachment)
        val request = seen.single()
        assertEquals("RIFF", request.body)
        assertEquals("audio/wav", request.headers["content-type"])
        assertEquals("my+song.wav", request.headers["x-filename"])
        assertEquals("Bearer test-key", request.headers["authorization"])
    }

    @Test
    fun `a very long file name is cut on a whole letter and keeps its ending`() {
        routes["POST /v1/files"] = 201 to """{"id":"f1"}"""
        val names = listOf("\uD83C\uDFB5".repeat(3_000) + ".wav", "a".repeat(9_000) + ".tar.gz", "." + "b".repeat(9_000), "c".repeat(9_000), "short.wav")
        for (name in names) client.upload(name, "audio/wav", 4, "RIFF".byteInputStream())
        val sent = seen.map { it.headers.getValue("x-filename") }
        assertTrue(sent.all { it.length <= 1024 }, sent.map { it.length }.toString())
        val read = sent.map { java.net.URLDecoder.decode(it, "UTF-8") }
        assertEquals("\uD83C\uDFB5".repeat(85) + ".wav", read[0])
        assertEquals(listOf("a".repeat(1_021) + ".gz", "." + "b".repeat(1_023), "c".repeat(1_024), "short.wav"), read.drop(1))
    }

    @Test
    fun `refuses files over the size limit without sending them`() {
        val error = assertFailsWith<ArtyException> { client.upload("big.mp4", "video/mp4", ArtyClient.MAX_UPLOAD_BYTES + 1, "".byteInputStream()) }
        assertEquals(413, error.status)
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `sends attachments as file content parts`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job2","status":"running"}"""
        val photo = Attachment("f9", "cat.jpg", "image/jpeg", "image", 10)
        client.startChat(listOf(ChatMessage("user", "what is this?", listOf(photo))), "Arty")
        val parts = JSONObject(seen.single().body).getJSONArray("messages").getJSONObject(0).getJSONArray("content")
        assertEquals("what is this?", parts.getJSONObject(0).getString("text"))
        assertEquals("file", parts.getJSONObject(1).getString("type"))
        assertEquals("f9", parts.getJSONObject(1).getJSONObject("file").getString("file_id"))
    }

    @Test
    fun `downloads through the app's own server whatever host the link names`() {
        routes["GET /arty-files/f1/tok/cat.png"] = 200 to "PNGDATA"
        val out = java.io.ByteArrayOutputStream()
        client.download("https://192.0.2.13:8443/arty-files/f1/tok/cat.png", out)
        assertEquals("PNGDATA", out.toString())
        assertEquals("access-id", seen.single().headers["cf-access-client-id"])
    }

    @Test
    fun `a file name written raw in a reply is encoded instead of crashing`() {
        mapOf(
            "My Report.pdf" to "My%20Report.pdf",
            "chart[1].png" to "chart%5B1%5D.png",
            "50%.png" to "50%25.png",
            "My%20Report.pdf" to "My%20Report.pdf",
        ).forEach { (written, sent) ->
            routes["GET /arty-files/f1/tok/$sent"] = 200 to "DATA"
            val out = java.io.ByteArrayOutputStream()
            client.download("https://x/arty-files/f1/tok/$written", out)
            assertEquals("DATA", out.toString(), written)
        }
    }

    @Test
    fun `the saved name of a download is decoded, and a stray percent sign is kept as written`() {
        assertEquals("My Report.pdf", ArtyClient.downloadName("https://x/arty-files/a/b/My%20Report.pdf?x=1"))
        assertEquals("50%.png", ArtyClient.downloadName("https://x/arty-files/a/b/50%.png"))
        assertEquals("arty-file", ArtyClient.downloadName("https://x/arty-files/a/b/"))
    }

    @Test
    fun `a link that only mentions arty-files is not fetched`() {
        listOf("https://x/arty-files/../v1/memory", "https://x/arty-files/%2e%2e/v1/a/b", "/arty-files/a/b/").forEach { link ->
            val error = assertFailsWith<ArtyException> { client.download(link, java.io.ByteArrayOutputStream()) }
            assertEquals("That isn't a file from Arty.", error.message, link)
        }
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `an expired download says so`() {
        val error = assertFailsWith<ArtyException> { client.download("https://x/arty-files/gone/tok/a.png", java.io.ByteArrayOutputStream()) }
        assertTrue(error.message!!.contains("24 hours"))
    }

    @Test
    fun `reads the announcements feed and where to continue from`() {
        routes["GET /v1/announcements?after=4&wait=50"] = 200 to
            """{"announcements":[{"id":5,"kind":"approval","title":"Arty wants approval","message":"Post this?","task_id":9,"actions":["approve","deny"],"created":1}],"last":5}"""
        val feed = client.announcements(4, 50)
        assertEquals(5, feed.last)
        val item = feed.announcements.single()
        assertEquals(9L, item.taskId)
        assertEquals(listOf("approve", "deny"), item.actions)
        assertEquals(NotificationCategory.Approvals, item.category)
    }

    @Test
    fun `reads each announcement's category, and falls back to its kind for an older brain`() {
        routes["GET /v1/announcements?after=0&wait=0"] = 200 to
            """{"announcements":[{"id":6,"kind":"message","category":"email","title":"Important email","message":"Sam","task_id":null,"actions":[],"created":1},
            {"id":7,"kind":"reminder","title":"Reminder","message":"Bins","task_id":null,"actions":[],"created":2}],"last":7}"""
        val feed = client.announcements(0)
        assertEquals(listOf(NotificationCategory.Email, NotificationCategory.Reminders), feed.announcements.map { it.category })
    }

    @Test
    fun `an empty feed keeps the place`() {
        routes["GET /v1/announcements?after=0&wait=0"] = 200 to """{"announcements":[],"last":12}"""
        val feed = client.announcements(0)
        assertTrue(feed.announcements.isEmpty())
        assertEquals(12, feed.last)
    }

    @Test
    fun `reads calendar events, Arty's with an id and Google's without`() {
        routes["GET /v1/calendar?days=7"] = 200 to """{"events":[
            {"id":3,"title":"Dentist","start":"2026-10-27T15:00:00+00:00","end":"2026-10-27T15:30:00+00:00","all_day":false,"location":"High St","repeats":false,"calendar":"Arty"},
            {"title":"Bank holiday","start":"2026-12-25T00:00:00+00:00","end":"2026-12-26T00:00:00+00:00","all_day":true,"location":"","calendar":"UK holidays"}],"problems":[]}"""
        val events = client.calendar(7)
        assertEquals(3L, events[0].id)
        assertNull(events[1].id)
        assertTrue(events[1].allDay)
    }

    @Test
    fun `adds an event from plain words`() {
        routes["POST /v1/calendar"] = 201 to """{"message":"Added to the calendar: #4 Tue 27 Oct 15:00-16:00: Gym."}"""
        assertTrue(client.addEvent("Gym", "Tuesday 3pm").startsWith("Added"))
        val sent = JSONObject(seen.single().body)
        assertEquals("Tuesday 3pm", sent.getString("when"))
    }

    @Test
    fun `plain http proves the server knows the key before sending it, with a fresh nonce each time`() {
        routes["GET /v1/memory"] = 200 to """{"entities":[]}"""
        client.memory()
        client.memory()
        assertEquals(2, identityNonces.size)
        assertNotEquals(identityNonces[0], identityNonces[1])
        assertTrue(identityNonces.all { it.matches(Regex("[0-9a-f]{32}")) })
        assertEquals(2, seen.size)
    }

    @Test
    fun `one client proves a plain http server once and then reuses the proof`() {
        routes["GET /v1/memory"] = 200 to """{"entities":[]}"""
        val sameClient = client
        repeat(3) { sameClient.memory() }
        assertEquals(1, identityNonces.size)
        assertEquals(3, seen.size)
    }

    @Test
    fun `an auth failure forgets the proof so the next request proves the server again`() {
        routes["GET /v1/memory"] = 200 to """{"entities":[]}"""
        val sameClient = client
        sameClient.memory()
        routes["GET /v1/memory"] = 401 to """{"error":{"message":"bad key"}}"""
        assertEquals(401, assertFailsWith<ArtyException> { sameClient.memory() }.status)
        routes["GET /v1/memory"] = 200 to """{"entities":[]}"""
        sameClient.memory()
        sameClient.memory()
        assertEquals(2, identityNonces.size)
    }

    @Test
    fun `a proof is only reused for its lifetime`() {
        routes["GET /v1/memory"] = 200 to """{"entities":[]}"""
        var nowMs = 1_000L
        val timedClient = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), clockMs = { nowMs })
        timedClient.memory()
        nowMs += ArtyClient.IDENTITY_PROOF_LIFETIME_MS - 1
        timedClient.memory()
        assertEquals(1, identityNonces.size)
        nowMs += 1
        timedClient.memory()
        assertEquals(2, identityNonces.size)
    }

    @Test
    fun `a server that can't prove it knows the key never gets it`() {
        identityKeys = listOf("someone-elses-key")
        routes["GET /v1/memory"] = 200 to """{"entities":[]}"""
        val error = assertFailsWith<ArtyException> { client.memory() }
        assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, error.status)
        assertTrue(error.message!!.contains("isn't your Arty"))
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `a brain too old to prove itself over plain http is refused`() {
        identityStatus = 404
        val error = assertFailsWith<ArtyException> { client.memory() }
        assertEquals(ArtyClient.IDENTITY_NOT_PROVEN, error.status)
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `https skips the identity check`() {
        val error = assertFailsWith<ArtyException> {
            ArtyClient(ArtyConfig("https://127.0.0.1:1", "k"), connectTimeoutMs = 500).memory()
        }
        assertEquals(0, error.status)
        assertTrue(identityNonces.isEmpty())
    }

    @Test
    fun `a Cloudflare login redirect is reported as refused and not followed`() {
        routes["redirect /v1/memory"] = 302 to "https://team.example/cdn-cgi/access/login"
        routes["GET /login"] = 200 to """{"entities":[]}"""
        val error = assertFailsWith<ArtyException> { client.memory() }
        assertEquals(403, error.status)
        assertTrue(error.message!!.contains("Cloudflare refused"))
        assertTrue(seen.none { it.path == "/login" })
    }

    private fun proofFor(key: String, nonce: String): String {
        val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key.toByteArray(), "HmacSHA256")) }
        return mac.doFinal("arty-identity:$nonce".toByteArray()).joinToString("") { "%02x".format(it) }
    }

    @Test
    fun `follows and steers an Arty CLI session through the brain`() {
        val session = "0123456789abcdef"
        routes["GET /v1/remote/sessions"] = 200 to """{"sessions":[{"id":"$session","name":"Laptop","folder":"repo","model":"m","mode":"default","waiting_for":[{"request_id":"r1","tool":"bash","text":"pytest"}]}]}"""
        routes["GET /v1/remote/sessions/$session/events?after=2&wait=20"] = 200 to """{"events":[{"seq":3,"type":"assistant","text":"Done."},{"seq":4,"type":"permission_answered","request_id":"r1","allow":true,"by":"Phone"}],"next":4,"ended":false,"missed":false}"""
        routes["POST /v1/remote/sessions/$session/messages"] = 200 to """{"ok":true}"""
        routes["POST /v1/remote/sessions/$session/answers"] = 200 to """{"ok":true}"""
        routes["POST /v1/remote/sessions/$session/interrupt"] = 200 to """{"ok":true}"""
        val listed = client.remoteSessions().single()
        assertEquals("Laptop", listed.name)
        assertEquals(listOf(PermissionRequest("r1", "bash", "pytest")), listed.waitingFor)
        val read = client.remoteEvents(session, after = 2, waitSeconds = 99)
        assertEquals(4L, read.next)
        assertEquals(listOf("assistant", "permission_answered"), read.events.map { it.type })
        assertEquals(true, read.events[1].allow)
        client.remoteMessage(session, "run the tests")
        client.remoteAnswer(session, "r1", allow = false)
        client.remoteInterrupt(session)
        assertEquals("""{"text":"run the tests"}""", seen[2].body)
        assertEquals(JSONObject("""{"request_id":"r1","allow":false}""").toString(), JSONObject(seen[3].body).toString())
        assertEquals("POST /v1/remote/sessions/$session/interrupt", "${seen[4].method} ${seen[4].path}")
    }

    @Test
    fun `a bad session id never reaches the brain`() {
        assertFailsWith<ArtyException> { client.remoteEvents("../devices", 0, 0) }
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `a chat job carries the chat id`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job3","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", chatId = "1f0c-77aa")
        assertEquals("1f0c-77aa", JSONObject(seen.single().body).getString("chat_id"))
    }

    @Test
    fun `a chat job carries its turn id only when it has one`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job9","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", turnId = "turn-1")
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        assertEquals("turn-1", JSONObject(seen[0].body).getString("turn_id"))
        assertFalse(JSONObject(seen[1].body).has("turn_id"))
    }

    @Test
    fun `a request that never connected says it never left, one that timed out after connecting does not`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job10","status":"running"}"""
        slowRoutes["POST /v1/chat/jobs"] = 1_500
        val impatient = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), readTimeoutMs = 300)
        val timedOut = assertFailsWith<ArtyException> { impatient.startChat(listOf(ChatMessage("user", "hello")), "Arty") }
        assertEquals(0, timedOut.status)
        assertFalse(timedOut.neverSent)
        val closed = ArtyClient(ArtyConfig("http://127.0.0.1:1/", "test-key"))
        val refused = assertFailsWith<ArtyException> { closed.startChat(listOf(ChatMessage("user", "hello")), "Arty") }
        assertEquals(0, refused.status)
        assertTrue(refused.neverSent)
    }

    @Test
    fun `a chat job carries the chosen reply mode as a real boolean`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job5","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", replyMode = ReplyMode.THINKING)
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", replyMode = ReplyMode.INSTANT)
        assertEquals(listOf(true, false), seen.map { JSONObject(it.body).get("arty_thinking") })
    }

    @Test
    fun `a chat job carries the confidence percentage only when there is one`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job8","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", confidence = 85)
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        assertEquals(85, JSONObject(seen[0].body).getInt("arty_confidence"))
        assertFalse(JSONObject(seen[1].body).has("arty_confidence"))
    }

    @Test
    fun `a chat job without a reply mode leaves thinking to the brain`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job6","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        assertFalse(JSONObject(seen.single().body).has("arty_thinking"))
    }

    @Test
    fun `a chat job without a chat id sends none`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job4","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        assertTrue(!JSONObject(seen.single().body).has("chat_id"))
    }

    @Test
    fun `reads what is held`() {
        routes["GET /v1/held"] = 200 to """{"held":[{"id":"a1","tool":"email_send","kind":"send","summary":"Email to Robin","state":"counting","created":1.0,"runs_at":9.0,"seconds_left":7.4},{"id":"b2","tool":"note_delete","kind":"delete","summary":"","state":"done","seconds_left":null}]}"""
        val held = client.held()
        assertEquals(listOf("a1", "b2"), held.map { it.id })
        assertEquals(7.4, held[0].secondsLeft)
        assertNull(held[1].secondsLeft)
        assertEquals("delete", held[1].kind)
    }

    @Test
    fun `undo posts to the item`() {
        routes["POST /v1/held/a1/undo"] = 200 to """{"undone":[{"id":"a1"}]}"""
        assertEquals(UndoOutcome.Stopped, client.undoHeld("a1"))
        assertEquals("POST /v1/held/a1/undo", "${seen.single().method} ${seen.single().path}")
    }

    @Test
    fun `undo that comes too late is told apart`() {
        routes["POST /v1/held/a1/undo"] = 409 to """{"error":{"message":"it already ran"}}"""
        routes["POST /v1/held/b2/undo"] = 404 to """{"error":{"message":"unknown"}}"""
        assertEquals(UndoOutcome.TooLate, client.undoHeld("a1"))
        assertEquals(UndoOutcome.Gone, client.undoHeld("b2"))
    }

    @Test
    fun `undo with any other failure is raised`() {
        routes["POST /v1/held/a1/undo"] = 500 to """{"error":{"message":"broken"}}"""
        assertEquals(500, assertFailsWith<ArtyException> { client.undoHeld("a1") }.status)
    }

    @Test
    fun `an id that is not a plain id never reaches the brain`() {
        assertFailsWith<ArtyException> { client.undoHeld("../undo") }
        assertFailsWith<ArtyException> { client.cancelLater("1/../2") }
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `reads the wait note`() {
        routes["GET /v1/wait"] = 200 to """{"busy":true,"reason":"training","message":"the GPU is training my own model","delayed":true,"estimate_seconds":150,"estimate":"about 3 minutes"}"""
        val wait = client.wait()
        assertTrue(wait.delayed)
        assertEquals("training", wait.reason)
        assertEquals(150, wait.estimateSeconds)
        routes["GET /v1/wait"] = 200 to """{"busy":false,"delayed":false,"estimate":null,"estimate_seconds":null,"message":""}"""
        assertNull(client.wait().estimateSeconds)
    }

    @Test
    fun `a running chat job brings its own wait note`() {
        routes["GET /v1/chat/jobs/j9"] = 200 to """{"id":"j9","status":"running","wait":{"delayed":true,"reason":"training","estimate_seconds":90,"ahead":0}}"""
        val wait = client.chatJob("j9").wait
        assertEquals(WaitInfo(true, "training", 90), wait)
        routes["GET /v1/chat/jobs/j8"] = 200 to """{"id":"j8","status":"running"}"""
        assertNull(client.chatJob("j8").wait)
    }

    @Test
    fun `the brain's own words for the wait come along, with whether the computer is busy`() {
        routes["GET /v1/wait"] = 200 to "{\"busy\":false,\"reason\":null,\"delayed\":true,\"words\":\"Arty is answering another chat first.\"}"
        assertEquals(WaitInfo(true, "", null, "Arty is answering another chat first.", isBusy = false), client.wait())
    }

    @Test
    fun `the later page brings the brain's words, the place in line and the jobs, and one can go first`() {
        routes["GET /v1/later"] = 200 to "{\"items\":[{\"id\":5,\"message\":\"q\",\"status\":\"waiting\",\"state_words\":\"Waiting, number 2 in line\",\"place\":2,\"created\":1.0}]," +
            "\"jobs\":[{\"id\":7,\"title\":\"Tidy up\",\"status\":\"running\",\"state_words\":\"Running\",\"answer\":null,\"created\":2.0}]}"
        val page = client.later()
        assertEquals(listOf(LaterItem("5", "q", "waiting", null, 1.0, "Waiting, number 2 in line", 2)), page.items)
        assertEquals(listOf(LaterJob(7, "Tidy up", "running", "Running", null, 2.0)), page.jobs)
        routes["POST /v1/later/5/front"] = 200 to "{\"id\":5}"
        client.answerNext("5")
        assertEquals("POST /v1/later/5/front", "${seen.last().method} ${seen.last().path}")
        assertFailsWith<ArtyException> { client.answerNext("5/../6") }
        assertEquals(2, seen.size)
    }

    @Test
    fun `where each fact came from is read from every page`() {
        routes["GET /v1/memory/facts?offset=0&limit=200"] = 200 to "{\"facts\":[{\"entity\":\"Robin\",\"fact\":\"likes tea\",\"came_from\":\"you said on 18 Dec 2026, sure\"},{\"entity\":\"Empty\",\"fact\":null,\"came_from\":null}],\"next_offset\":200}"
        routes["GET /v1/memory/facts?offset=200&limit=200"] = 200 to "{\"facts\":[{\"entity\":\"Robin\",\"fact\":\"has a cat\",\"came_from\":null},{\"entity\":\"Robin\",\"fact\":\"old brain\"}],\"next_offset\":200}"
        val origins = CompletableFuture.supplyAsync(client::memoryOrigins).get(LONGEST_WAIT_S, TimeUnit.SECONDS)
        assertEquals("You said on 18 Dec 2026, sure", origins.of("Robin", "likes tea"))
        assertEquals("No record of where this came from", origins.of("Robin", "has a cat"))
        assertNull(origins.of("Robin", "old brain"))
        assertNull(origins.of("Sam", "likes tea"))
        assertEquals(2, seen.size)
    }

    @Test
    fun `a reason goes along with the rating, and none is sent without one`() {
        routes["POST /v1/ratings"] = 200 to "{\"id\":12}"
        client.rate("It is Tuesday.", "down", "what day is it", "It is Monday")
        client.rate("It is Tuesday.", "down", "what day is it")
        assertEquals("It is Monday", JSONObject(seen[0].body).getString("note"))
        assertFalse(JSONObject(seen[1].body).has("note"))
    }

    @Test
    fun `lists the later queue and cancels a waiting item`() {
        routes["GET /v1/later"] = 200 to """{"items":[{"id":5,"message":"why is the sky blue","status":"waiting","answer":null,"created":100.5},{"id":4,"message":"hi there you","status":"done","answer":"Hello","created":90.0}],"waiting":1}"""
        routes["DELETE /v1/later/5"] = 200 to """{"id":5,"status":"cancelled"}"""
        val items = client.later().items
        assertEquals(listOf("5", "4"), items.map { it.id })
        assertNull(items[0].answer)
        assertEquals("Hello", items[1].answer)
        assertTrue(client.cancelLater("5"))
    }

    @Test
    fun `makes lists and revokes share links on the brain's routes`() {
        val made = """{"id":9,"kind":"later","source_id":4,"title":"hi there you","created":90.0,"expires":604890.0,"files":[],"path":"/shared/abc","url":"http://arty.home:8081/shared/abc","reach":"home"}"""
        routes["POST /v1/shares"] = 201 to made
        routes["GET /v1/shares"] = 200 to """{"shares":[{"id":9,"kind":"later","source_id":4,"title":"hi there you","created":90.0,"expires":604890.0,"files":[],"reach":"anywhere"}]}"""
        routes["DELETE /v1/shares/9"] = 200 to """{"ok":true}"""
        val link = client.createShare("later", "4", 24)
        assertEquals(ShareLink("9", "hi there you", 604890.0, "http://arty.home:8081/shared/abc", "home"), link)
        val sent = JSONObject(seen.single { it.method == "POST" }.body)
        assertEquals("later", sent.getString("kind"))
        assertEquals(4, sent.getInt("id"))
        assertEquals(24, sent.getInt("hours"))
        assertEquals(listOf("9"), client.shares().map { it.id })
        assertEquals("", client.shares().single().url)
        assertEquals("anywhere", client.shares().single().reach)
        client.revokeShare("9")
        assertEquals("DELETE /v1/shares/9", seen.last().let { "${it.method} ${it.path}" })
    }

    @Test
    fun `a share id that isn't a number is refused before anything is sent`() {
        assertFailsWith<ArtyException> { client.revokeShare("../tasks") }
        assertFailsWith<ArtyException> { client.createShare("later", "4/../1", 24) }
        assertTrue(seen.isEmpty())
    }

    @Test
    fun `cancelling an item that is already being answered says so`() {
        routes["DELETE /v1/later/5"] = 409 to """{"error":{"message":"being answered"}}"""
        assertEquals(false, client.cancelLater("5"))
    }

    @Test
    fun `learned facts skip names with no time and stop paging once untimed facts start`() {
        routes["GET /v1/memory/facts?offset=0&limit=20"] = 200 to """{"facts":[{"entity":"Robin","type":"person","fact":"likes tea","learned":1796000000,"source":"chat"},{"entity":"Nova","type":"x","fact":null,"learned":null,"source":null},{"entity":"Atlas","type":"x","fact":"old","learned":null,"source":null}],"total":60,"offset":0,"limit":20,"next_offset":20}"""
        val page = client.learnedFacts(0)
        assertEquals(listOf("likes tea"), page.facts.map { it.fact })
        assertEquals("chat", page.facts.single().source)
        assertNull(page.nextOffset)
    }

    @Test
    fun `a full page of timed facts gives the next page`() {
        routes["GET /v1/memory/facts?offset=0&limit=20"] = 200 to """{"facts":[{"entity":"Robin","type":"person","fact":"likes tea","learned":1796000000,"source":"chat"}],"total":60,"offset":0,"limit":20,"next_offset":20}"""
        assertEquals(20, client.learnedFacts(0).nextOffset)
    }

    @Test
    fun `a forget or change that was only partly applied brings its warning back`() {
        val warning = "It's out of my memory, but not everything worked."
        routes["POST /v1/memory/edit"] = 200 to JSONObject().put("entity", "Rowan").put("fact", "Likes coffee").put("warning", warning).toString()
        routes["POST /v1/memory/delete"] = 200 to JSONObject().put("entity", "Rowan").put("removed", "fact").put("warning", warning).toString()
        routes["POST /v1/memory/forget-recent"] = 200 to JSONObject().put("removed", 1).put("warning", warning).toString()
        assertEquals(warning, client.editMemory("Rowan", "Likes tea", "Likes coffee"))
        assertEquals(warning, client.deleteMemory("Rowan", "Likes coffee"))
        assertEquals(warning, client.forgetRecent(10).warning)
        routes["POST /v1/memory/delete"] = 200 to """{"entity":"Rowan","removed":"fact","warning":{"html":"<b>x</b>"}}"""
        assertNull(client.deleteMemory("Rowan", "Likes coffee"))
        routes["POST /v1/memory/forget-recent"] = 200 to """{"removed":1}"""
        assertNull(client.forgetRecent(10).warning)
    }

    @Test
    fun `the last learned page has no next offset`() {
        routes["GET /v1/memory/facts?offset=20&limit=20"] = 200 to """{"facts":[],"total":20,"offset":20,"limit":20,"next_offset":null}"""
        assertNull(client.learnedFacts(20).nextOffset)
    }

    @Test
    fun `forgets the last minutes`() {
        routes["POST /v1/memory/forget-recent"] = 200 to """{"minutes":15,"removed":2,"facts":[{"entity":"Robin","fact":"a"}],"entities_removed":["Robin"]}"""
        val result = client.forgetRecent(15)
        assertEquals(2, result.removed)
        assertEquals(listOf("Robin"), result.entitiesRemoved)
        assertEquals(15, JSONObject(seen.single().body).getInt("minutes"))
    }

    @Test
    fun `forgetting outside one to 1440 minutes never reaches the brain`() {
        listOf(0, -5, 1441, 100000).forEach { minutes -> assertFailsWith<ArtyException> { client.forgetRecent(minutes) } }
        assertTrue(seen.isEmpty())
        routes["POST /v1/memory/forget-recent"] = 200 to """{"minutes":1,"removed":0,"facts":[],"entities_removed":[]}"""
        client.forgetRecent(1)
        client.forgetRecent(1440)
        assertEquals(2, seen.size)
    }

    @Test
    fun `rates a reply with the question and this app's name`() {
        routes["POST /v1/ratings"] = 201 to """{"id":12,"rating":"up"}"""
        assertEquals(RatingOutcome.Saved(12), client.rate("It is Tuesday.", "up", "what day is it"))
        val sent = JSONObject(seen.single().body)
        assertEquals("It is Tuesday.", sent.getString("reply"))
        assertEquals("up", sent.getString("rating"))
        assertEquals("what day is it", sent.getString("message"))
        assertEquals("android", sent.getString("client"))
        assertTrue(!sent.has("private"))
    }

    @Test
    fun `a refused or unknown rating is quiet`() {
        routes["POST /v1/ratings"] = 403 to """{"error":{"message":"private"}}"""
        assertEquals(RatingOutcome.Refused, client.rate("a reply", "down", null))
        routes["POST /v1/ratings"] = 404 to """{"error":{"message":"not in history"}}"""
        assertEquals(RatingOutcome.Refused, client.rate("a reply", "down", null))
        assertTrue(!JSONObject(seen[0].body).has("message"))
    }

    @Test
    fun `a rating that fails otherwise is raised`() {
        routes["POST /v1/ratings"] = 500 to """{"error":{"message":"broken"}}"""
        assertEquals(500, assertFailsWith<ArtyException> { client.rate("a reply", "up", null) }.status)
    }

    @Test
    fun `taking a rating off is a delete and a missing one is fine`() {
        routes["DELETE /v1/ratings/12"] = 200 to """{}"""
        client.removeRating(12)
        assertEquals("DELETE /v1/ratings/12", "${seen.single().method} ${seen.single().path}")
        client.removeRating(99)
    }

    @Test
    fun `models say which are private`() {
        routes["GET /v1/models?remote=1"] = 200 to """{"data":[{"id":"Arty"},{"id":"arty/nova","model":"nova","private":true}]}"""
        assertEquals(listOf(false, true), client.models().map { it.private })
    }

    @Test
    fun `a 403 that is not the brain's own answer is not a refusal`() {
        routes["POST /v1/ratings"] = 403 to "<html>Forbidden</html>"
        val error = assertFailsWith<ArtyException> { client.rate("a reply", "up", null) }
        assertTrue(!error.fromBrain)
        assertEquals(403, error.status)
    }

    @Test
    fun `a lapsed Cloudflare Access session is told apart and is not a refusal`() {
        routes["redirect /v1/ratings"] = 302 to "https://team.example/cdn-cgi/access/login"
        val error = assertFailsWith<ArtyException> { client.rate("a reply", "up", null) }
        assertTrue(error.accessLapsed)
        assertTrue(!Ratings.isQuietRefusal(error))
        assertEquals(Problem.ACCESS_LAPSED, Problem.text(error, "keep that rating"))
    }

    @Test
    fun `the brain's own words are not shown as they are`() {
        routes["POST /v1/held/a1/undo"] = 500 to """{"error":{"message":"Traceback: sqlite error in held_actions"}}"""
        val error = assertFailsWith<ArtyException> { client.undoHeld("a1") }
        assertTrue(error.fromBrain)
        assertEquals("Arty couldn't stop that just now. Try again in a bit.", Problem.text(error, "stop that"))
    }

    @Test
    fun `a redirect that is not the Access login is not called a lapsed sign-in`() {
        routes["redirect /v1/memory"] = 301 to "https://example.org/v1/memory"
        val error = assertFailsWith<ArtyException> { client.memory() }
        assertTrue(!error.accessLapsed)
        assertTrue(!Problem.text(error, "load that").contains("Cloudflare"))
        assertTrue(Problem.text(error, "load that").contains("full https address in Brain connection"))
    }

    @Test
    fun `a redirect to the Access host is a lapsed sign-in`() {
        routes["redirect /v1/memory"] = 302 to "https://myteam.cloudflareaccess.com/cdn-cgi/access/login/x"
        assertTrue(assertFailsWith<ArtyException> { client.memory() }.accessLapsed)
    }

    @Test
    fun `a held item without an id is skipped and the rest are kept`() {
        routes["GET /v1/held"] = 200 to """{"held":[{"tool":"email_send","kind":"send","state":"counting","seconds_left":5},{"id":"b2","kind":"send","summary":"x","state":"counting","seconds_left":4},"junk",null]}"""
        assertEquals(listOf("b2"), client.held().map { it.id })
    }

    @Test
    fun `a learned fact with a bad time is skipped and the rest are kept`() {
        routes["GET /v1/memory/facts?offset=0&limit=20"] = 200 to """{"facts":[{"entity":"Robin","fact":"a","learned":"soon"},{"entity":"Robin","fact":"b","learned":1796000000},{"entity":"Robin","fact":"c"},5],"next_offset":20}"""
        assertEquals(listOf("b"), client.learnedFacts(0).facts.map { it.fact })
    }

    @Test
    fun `the busy check gives up after its short timeout`() {
        routes["GET /v1/wait"] = 200 to """{"delayed":false}"""
        slowRoutes["GET /v1/wait"] = 1_500
        val quick = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), quickTimeoutMs = 300)
        val started = System.nanoTime()
        assertFailsWith<ArtyException> { quick.wait() }
        assertTrue((System.nanoTime() - started) / 1_000_000 < 1_200)
    }

    @Test
    fun `the held check gives up after its short timeout`() {
        routes["GET /v1/held"] = 200 to """{"held":[]}"""
        slowRoutes["GET /v1/held"] = 1_500
        val quick = ArtyClient(ArtyConfig("http://127.0.0.1:${server.address.port}/", "test-key"), quickTimeoutMs = 300)
        val started = System.nanoTime()
        assertFailsWith<ArtyException> { quick.held() }
        assertTrue((System.nanoTime() - started) / 1_000_000 < 1_200)
    }

    @Test
    fun `reads what can be undone and undoes one entry by its id`() {
        routes["GET /v1/undo"] = 200 to """{"items":[{"id":"held-a1","kind":"send","what":"Email to Sam","state":"Not sent yet","can_undo":true,"created":50.5,"seconds_left":8.0},{"id":"notes-3-ab","kind":"notes","what":"Note","state":"Added by Arty","can_undo":true,"created":40,"seconds_left":null}],"window_minutes":120}"""
        routes["POST /v1/undo/notes-3-ab"] = 200 to """{"undone":true,"message":"Undone. Arty removed note."}"""
        val list = client.undoList()
        assertEquals(120, list.windowMinutes)
        assertEquals(UndoEntry("held-a1", "send", "Email to Sam", "Not sent yet", true, 50.5, 8.0), list.items[0])
        assertNull(list.items[1].secondsLeft)
        assertEquals("Undone. Arty removed note.", client.undoEntry("notes-3-ab"))
        assertFailsWith<ArtyException> { client.undoEntry("../tasks/3/approve") }
        assertEquals("/v1/undo/notes-3-ab", seen.last().path)
    }

    @Test
    fun `only a turn that is read aloud is asked for as a spoken one`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", isSpoken = true)
        assertTrue(JSONObject(seen.last().body).getBoolean("arty_spoken"))
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        assertFalse(JSONObject(seen.last().body).has("arty_spoken"))
    }

    @Test
    fun `a spoken turn asks for quick first words and busy lines, a read one for neither`() {
        routes["POST /v1/chat/jobs"] = 202 to """{"id":"job1","status":"running"}"""
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty", isSpoken = true)
        val spoken = JSONObject(seen.last().body)
        assertTrue(spoken.getBoolean("arty_quick_first"))
        assertTrue(spoken.getBoolean("arty_busy_voice"))
        client.startChat(listOf(ChatMessage("user", "hello")), "Arty")
        val read = JSONObject(seen.last().body)
        assertFalse(read.has("arty_quick_first"))
        assertFalse(read.has("arty_busy_voice"))
    }

    @Test
    fun `a job carries its newest busy line apart from the reply`() {
        routes["GET /v1/chat/jobs/a"] = 200 to """{"id":"a","status":"running","busy_line":{"id":2,"text":"I'm still working on the answer."}}"""
        routes["GET /v1/chat/jobs/b"] = 200 to """{"id":"b","status":"running","busy_line":null}"""
        val job = client.chatJob("a")
        assertEquals(BusyLine(2, "I'm still working on the answer."), job.busyLine)
        assertNull(job.partial)
        assertNull(client.chatJob("b").busyLine)
    }

    @Test
    fun `reads the check-ins and what waits`() {
        routes["GET /v1/check-ins"] = 200 to """{"check_ins":[{"id":3,"about":"my knee","own":[],"way":"call","wait_minutes":30,"when":"every day at 20:00","paused":false,"once_a_week_for_now":false,"next":1766606400.0,"waiting":{"id":3,"title":"Your check-in is ready","due":1766520000.0,"phase":"ready","way":"call","until":1766521800.0,"asks_to_go_on":false}},{"id":4,"about":"","own":["tasks"],"way":"message","wait_minutes":5,"when":"sundays at 18:00","paused":true,"once_a_week_for_now":true,"next":null,"waiting":null}],"most":8}"""
        routes["GET /v1/check-ins/waiting"] = 200 to """{"waiting":[{"id":4,"title":"A check-in is past due","due":10.0,"phase":"past_due","way":"message","until":null,"asks_to_go_on":true}]}"""
        val waiting = CheckInWaiting(3, "Your check-in is ready", 1766520000.0, "ready", "call", 1766521800.0, false)
        assertEquals(
            listOf(
                CheckIn(3, "my knee", "call", "every day at 20:00", false, false, 1766606400.0, waiting),
                CheckIn(4, "", "message", "sundays at 18:00", true, true, null, null),
            ),
            client.checkIns(),
        )
        assertEquals(listOf(CheckInWaiting(4, "A check-in is past due", 10.0, "past_due", "message", null, true)), client.checkInsWaiting())
    }

    @Test
    fun `starts a check-in with its due time and refuses a chat id that is not plain`() {
        routes["POST /v1/check-ins/3/start"] = 200 to """{"id":3,"chat_id":"check-in-3-ab","opening":"How was your day?"}"""
        assertEquals(CheckInStart("check-in-3-ab", "How was your day?"), client.startCheckIn(3, 1766520000.0, byCall = true))
        val sent = JSONObject(seen.last().body)
        assertEquals(1766520000.0, sent.getDouble("due"))
        assertEquals("call", sent.getString("by"))
        routes["POST /v1/check-ins/3/start"] = 200 to """{"id":3,"chat_id":"../../x","opening":"Hi"}"""
        assertFailsWith<ArtyException> { client.startCheckIn(3, null, byCall = false) }
        assertEquals(setOf("by"), JSONObject(seen.last().body).keySet())
    }

    @Test
    fun `steps, deletes and reports check-ins and asks for the quiet hours`() {
        routes["POST /v1/check-ins/3/skip"] = 200 to """{"id":3,"waiting":null}"""
        routes["DELETE /v1/check-ins/3"] = 200 to """{"ok":true}"""
        routes["POST /v1/check-ins/app"] = 200 to """{"calls":true}"""
        routes["GET /v1/quiet-hours"] = 200 to """{"enabled":true,"quiet_now":true}"""
        client.stepCheckIn(3, "skip", 10.0)
        assertEquals(10.0, JSONObject(seen.last().body).getDouble("due"))
        client.deleteCheckIn(3)
        client.reportCheckInApp("android-ab12", calls = true, inCall = false)
        assertEquals(mapOf("app" to "android-ab12", "calls" to true, "in_call" to false), JSONObject(seen.last().body).toMap())
        assertTrue(client.isQuietNow())
        routes["GET /v1/quiet-hours"] = 200 to "{}"
        assertFailsWith<ArtyException> { client.isQuietNow() }
    }

    @Test
    fun `an announcement names the check-in it is about`() {
        routes["GET /v1/announcements?after=0&wait=0"] = 200 to """{"announcements":[{"id":1,"kind":"check_in","title":"Your check-in is ready","message":"","task_id":null,"actions":["start","skip"],"check_in":3},{"id":2,"kind":"check_in","title":"2 check-ins are past due","message":"","task_id":null,"actions":["open"],"check_in":null}],"last":2}"""
        assertEquals(listOf(3L, null), client.announcements(0).announcements.map { it.checkIn })
    }

    @Test
    fun `opens Arty's PC with a ticket and carries the session in a header, never in an address`() {
        routes["GET /v1/own-pc?via=android"] = 200 to """{"enabled":true,"state":"held","holder":"Sam's phone","here":false}"""
        routes["POST /v1/own-pc/tickets"] = 201 to """{"ticket":"t1","expires_in":30}"""
        routes["POST /v1/own-pc/sessions"] = 201 to """{"session":"s1","width":1280,"height":720}"""
        routes["GET /v1/own-pc/frame?after="] = 200 to "jpeg"
        routes["GET /v1/own-pc/frame?after=m1"] = 204 to ""
        routes["POST /v1/own-pc/input"] = 200 to """{"done":true}"""
        routes["POST /v1/own-pc/take"] = 200 to """{"enabled":true,"state":"held","holder":"This phone","here":true}"""
        routes["POST /v1/own-pc/hand-back"] = 200 to """{"enabled":true,"state":"free","holder":null,"here":false}"""
        assertEquals(OwnPcView(true, "held", "Sam's phone", false), client.ownPcView())
        assertEquals("s1", client.openPcSession())
        assertEquals(mapOf("ticket" to "t1", "via" to "android"), JSONObject(seen.last().body).toMap())
        val picture = client.pcPicture("s1", "")
        assertEquals("jpeg" to "m1", picture?.bytes?.decodeToString() to picture?.mark)
        assertNull(client.pcPicture("s1", "m1"))
        client.sendPcInput("s1", 4, listOf(PcEvent.press("down", "left", 0.5, 0.25), PcEvent.keys("ctrl", "a")))
        val sent = JSONObject(seen.last().body)
        assertEquals(4, sent.getInt("n"))
        assertEquals(mapOf("type" to "down", "button" to "left", "x" to 0.5, "y" to 0.25), sent.getJSONArray("events").getJSONObject(0).toMap().mapValues { (it.value as? Number)?.toDouble() ?: it.value })
        assertEquals("a", sent.getJSONArray("events").getJSONObject(1).getJSONArray("keys").getString(1))
        assertTrue(client.stepPc("s1", "take").isHere)
        assertEquals(listOf("s1"), seen.filter { it.path.contains("/frame") || it.path.endsWith("/input") || it.path.endsWith("/take") }.map { it.headers["x-arty-pc-session"] }.distinct())
        assertEquals("free", client.handBackPc().state)
        assertEquals(mapOf("via" to "android"), JSONObject(seen.last().body).toMap())
    }

    private val groupReply = """{"group":"rules","label":"Rules","revision":"r2","can_change":true,"why_not":"","settings":[],"saved":true,"warning":"Soon."}"""

    @Test
    fun `reads the settings pages and their groups`() {
        routes["GET /v1/settings"] = 200 to """{"groups":[{"id":"rules","label":"Rules"}],"can_change":false,"why_not":"Off.","safety_floors":["Always."],
            "file_only":[{"name":"keep_alive","label":"Loaded","needs_restart":true},{"name":"x","label":"X","needs_restart":false}],
            "services":[{"label":"Mail","is_set":true},{"label":"Music","is_set":false}]}"""
        routes["GET /v1/settings/rules"] = 200 to groupReply
        val overview = client.settingsOverview()
        assertEquals(listOf("rules" to "Rules"), overview.groups)
        assertEquals(false to "Off.", overview.canChange to overview.whyNot)
        assertEquals(listOf("Loaded (keep_alive), needs a restart", "X (x)"), overview.fileOnly)
        assertEquals(listOf("Mail: set", "Music: not set"), overview.services)
        assertEquals("r2", client.settingsGroup("rules").revision)
    }

    @Test
    fun `saves settings with the page's revision and, when asked, the yes and the typed key`() {
        routes["PUT /v1/settings/rules"] = 200 to groupReply
        assertEquals("Soon.", client.saveSettings("rules", "r1", mapOf("a" to null, "b" to listOf("x"), "c" to mapOf("d" to 2L)), null).warning)
        val plain = JSONObject(seen.last().body)
        assertEquals(setOf("revision", "values", "via"), plain.keySet())
        assertEquals("android", plain.getString("via"))
        assertTrue(plain.getJSONObject("values").isNull("a") && plain.getJSONObject("values").has("a"))
        assertEquals("x", plain.getJSONObject("values").getJSONArray("b").getString(0))
        assertEquals(2, plain.getJSONObject("values").getJSONObject("c").getInt("d"))
        client.saveSettings("rules", "r1", mapOf("a" to true), SettingsYes(listOf("One."), "owner"))
        val agreed = JSONObject(seen.last().body)
        assertEquals("One." to "owner", agreed.getJSONArray("agreed").getString(0) to agreed.getString("owner_key"))
    }

    @Test
    fun `tests a connection and undoes an earlier change`() {
        routes["POST /v1/settings/connections/test"] = 200 to """{"works":true,"model":"big","message":"It answered."}"""
        routes["GET /v1/settings/versions"] = 200 to """{"versions":[{"id":4,"time":12.5,"who":"Sam's phone","group":"rules","group_label":"Rules","changes":[{"setting":"s","label":"Tools","before":false,"after":true}]}]}"""
        routes["POST /v1/settings/versions/4/check"] = 200 to """{"ok":true,"revision":"r9"}"""
        routes["POST /v1/settings/versions/4/undo"] = 200 to groupReply
        assertEquals("It answered.", client.testConnection("mist", mapOf("name" to "Mist"), emptyList()))
        assertEquals(setOf("id", "provider"), JSONObject(seen.last().body).keySet())
        client.testConnection("mist", mapOf("name" to "Mist"), listOf("At home."))
        assertEquals("At home.", JSONObject(seen.last().body).getJSONArray("agreed").getString(0))
        assertEquals(listOf("Tools: off \u2192 on"), client.settingsVersions().single().changes.map { it.words })
        client.undoSettings(4, mapOf("mist" to "k"), null)
        assertEquals("k", JSONObject(seen[seen.size - 2].body).getJSONObject("keys").getString("mist"))
        val undone = JSONObject(seen.last().body)
        assertEquals("r9" to "k", undone.getString("revision") to undone.getJSONObject("keys").getString("mist"))
    }

    @Test
    fun `a typed key is used by a client of its own and never put in an error`() {
        identityKeys = listOf("test-key", "owner")
        routes["GET /v1/settings"] = 200 to "{}"
        client.withKey("owner").settingsOverview()
        assertEquals("Bearer owner", seen.last().headers["authorization"])
        val error = assertFailsWith<ArtyException> { client.withKey("ow\u00e9ner") }
        assertFalse(error.message.orEmpty().contains("ow"))
    }

    private fun lastSent() = JSONObject(seen.last().body).toMap()

    @Test
    fun `lists the online models and sends the trust with the code of the question and the typed key`() {
        routes["GET /v1/online-models"] = 200 to """{"providers":[{"id":"mist","name":"Mist","models":[{"model":"big","label":"Big one","trusted":true},{"model":"small","label":"","trusted":false}]}]}"""
        routes["PUT /v1/online-models/mist/trust"] = 200 to """{"providers":[]}"""
        val (big, small) = client.onlineModels()
        assertEquals(OnlineModel("mist", "Mist", "big", "Big one", true), big)
        assertEquals("small" to false, small.label to small.isTrusted)
        client.trustOnlineModel(big, false, null)
        assertEquals(mapOf<String, Any>("model" to "big", "trusted" to false), lastSent())
        client.trustOnlineModel(small, true, SettingsYes(listOf("Mist gets it."), "owner", "c0de"))
        assertEquals(mapOf<String, Any>("model" to "small", "trusted" to true, "agreed" to "c0de", "owner_key" to "owner"), lastSent())
    }

    @Test
    fun `asks the engine's extra runtimes by the brain's words, an install without a code first`() {
        val path = "/v1/engine/extra-runtimes"
        routes["GET $path"] = 200 to "{}"
        routes["GET $path?model=big%2Fone"] = 200 to """{"switched_on":true}"""
        routes["POST $path"] = 200 to "{}"
        assertFalse(client.extraRuntimes("").isSwitchedOn)
        assertTrue(client.extraRuntimes("big/one").isSwitchedOn)
        val sent = listOf<(ArtyClient) -> Unit>(
            { it.checkExtraRuntimes("") }, { it.checkExtraRuntimes("big") }, { it.installExtraRuntime("fast", null) }, { it.installExtraRuntime("fast", "c0de") },
            { it.useExtraRuntime("fast", "big") }, { it.useNormalRuntime("big") },
        ).map { ask ->
            ask(client)
            lastSent()
        }
        assertEquals(
            listOf<Map<String, Any>>(
                mapOf("action" to "check"), mapOf("action" to "check", "model" to "big"), mapOf("action" to "install", "id" to "fast"),
                mapOf("action" to "install", "id" to "fast", "agreed" to "c0de"), mapOf("action" to "use", "id" to "fast", "model" to "big"),
                mapOf("action" to "normal", "model" to "big"),
            ),
            sent,
        )
    }

    private companion object {
        const val LONGEST_WAIT_S = 10L
    }

    @Test
    fun `lists the engine's models, follows a download and sends the code of the question only with a yes`() {
        routes["GET /v1/engine/models"] = 200 to """{"can_change":true,"models":[{"name":"spare:7b"}]}"""
        routes["GET /v1/engine/models/download"] = 200 to """{"downloading":{"name":"some:8b","total":5,"completed":1},"last_download":null}"""
        routes["POST /v1/engine/models"] = 200 to """{"done":true}"""
        assertEquals("spare:7b", client.engineModels().models.single().name)
        assertEquals(ModelDownload("some:8b", 5, 1), client.modelDownload())
        client.changeEngineModel("download", "some:8b", null)
        client.changeEngineModel("remove", "spare:7b", "c0de")
        val sent = seen.filter { it.method == "POST" }.map { JSONObject(it.body).toMap() }
        assertEquals(listOf(mapOf("action" to "download", "model" to "some:8b"), mapOf("action" to "remove", "model" to "spare:7b", "agreed" to "c0de")), sent)
        assertEquals("", client.changeEngineModel("choose_card", "spare:7b", null, "GPU-a"))
        routes["POST /v1/engine/models"] = 200 to """{"done":true,"warning":"Not noted."}"""
        assertEquals("Not noted.", client.changeEngineModel("choose_card", "spare:7b", "c0de", "auto"))
        val chosen = mapOf("action" to "choose_card", "model" to "spare:7b", "via" to "android")
        assertEquals(
            listOf(chosen + ("card" to "GPU-a"), chosen + mapOf("card" to "auto", "agreed" to "c0de")),
            seen.filter { it.method == "POST" }.drop(2).map { JSONObject(it.body).toMap() },
        )
        routes.remove("GET /v1/engine/models")
        assertEquals(EngineModels.TOO_OLD, assertFailsWith<ArtyException> { client.engineModels() }.message)
    }

    private val turn = TurnAddress("chat-1", "t-81")

    @Test
    fun `a step is fetched with its turn and its chat`() {
        routes["GET /v1/chat/turns/t-81/steps/3"] = 200 to """{"turn_id":"t-81","id":3,"kind":"code","state":"done","sentence":"Ran a command","calls":[{"sentence":"Ran a command","state":"done","input":{"type":"text/plain","text":"ls","cut":false,"lines_left_out":0},"output":null}]}"""
        routes["GET /v1/chat/turns/t-81/steps"] = 200 to """{"turn_id":"t-81","steps":[{"id":3,"sentence":"Ran a command with ls"}]}"""
        assertEquals(StepOpened.Shown(listOf(StepCall("Ran a command", StepState.DONE, StepText("ls", TextLook.COMMAND), null))), client.stepDetails(turn, 3))
        assertEquals(mapOf(3L to "Ran a command with ls"), client.stepSentences(turn))
        assertEquals(listOf("chat-1", "chat-1"), seen.map { it.headers["x-arty-chat-id"] })
    }

    @Test
    fun `a step the brain forgot is no longer kept and any other trouble is not`() {
        assertEquals(StepOpened.NotKept, client.stepDetails(turn, 3))
        routes["GET /v1/chat/turns/t-81/steps/3"] = 500 to "{}"
        assertEquals(500, assertFailsWith<ArtyException> { client.stepDetails(turn, 3) }.status)
    }
}
