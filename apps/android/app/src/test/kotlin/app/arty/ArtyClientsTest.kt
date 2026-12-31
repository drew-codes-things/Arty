package app.arty

import android.content.ContextWrapper
import android.net.ConnectivityManager
import android.net.Network
import app.arty.core.ArtyClient
import app.arty.core.ArtyConfig
import app.arty.core.ArtyException
import app.arty.core.KnownNetworks
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.util.Collections
import kotlin.concurrent.thread
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

private class ConnectedPhone(private val connectivity: ConnectivityManager?) : ContextWrapper(null) {
    override fun getSystemService(name: String): Any? = connectivity.takeIf { name == CONNECTIVITY_SERVICE }
}

class ArtyClientsTest {
    private val asked = Collections.synchronizedList(mutableListOf<String>())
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

    private fun answer(connection: Socket) {
        val lines = connection.getInputStream().bufferedReader()
        val asks = (lines.readLine() ?: return).substringAfter(' ').substringBefore(' ')
        while (lines.readLine().isNotEmpty()) continue
        asked += asks.substringBefore('?')
        val reply = "{\"proofs\":[\"${ArtyClient.identityProof("test-key", asks.substringAfter("nonce=", ""))}\"],\"entities\":[]}"
        connection.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Length: ${reply.length}\r\nConnection: close\r\n\r\n$reply".toByteArray())
    }

    @AfterTest
    fun stop() {
        server.close()
        answering.join()
    }

    @Test
    fun `every client of the app asks the brain for a new proof once the phone is on another network`() {
        val connectivity = ConnectivityManager().apply { activeNetwork = Network() }
        val client = newArtyClient(ConnectedPhone(connectivity), ArtyConfig("http://127.0.0.1:${server.localPort}", "test-key"))
        repeat(2) { client.memory() }
        connectivity.activeNetwork = Network()
        client.memory()
        assertEquals(listOf("/v1/identity", "/v1/memory", "/v1/memory", "/v1/identity", "/v1/memory"), asked)
    }

    private fun clientOn(connectivity: ConnectivityManager?) =
        newArtyClient(ConnectedPhone(connectivity), ArtyConfig("http://127.0.0.1:${server.localPort}", "test-key"))

    @Test
    fun `another Wi-Fi under a VPN that stays asks for a new proof, the same networks in another order do not`() {
        val (vpn, home, cafe) = List(3) { Network() }
        val connectivity = ConnectivityManager().apply {
            activeNetwork = vpn
            allNetworks = arrayOf(vpn, home)
        }
        val client = clientOn(connectivity)
        client.memory()
        connectivity.allNetworks = arrayOf(home, vpn)
        client.memory()
        assertEquals(listOf("/v1/identity", "/v1/memory", "/v1/memory"), asked)
        asked.clear()
        connectivity.allNetworks = arrayOf(vpn, cafe)
        client.memory()
        assertEquals(listOf("/v1/identity", "/v1/memory"), asked)
    }

    @Test
    fun `networks that can't be read count as changed, so nothing with the key leaves`() {
        val unreadable = object : ConnectivityManager() {
            override var allNetworks: Array<Network>?
                get() = throw SecurityException("not now")
                set(_) = Unit
        }
        for (connectivity in listOf(null, ConnectivityManager().apply { allNetworks = null }, unreadable)) {
            val client = clientOn(connectivity)
            repeat(2) {
                val refused = assertFailsWith<ArtyException> { client.memory() }
                assertTrue(refused.neverSent)
                assertEquals(KnownNetworks.UNREADABLE, refused.message)
            }
        }
        assertFalse("/v1/memory" in asked)
    }

    @Test
    fun `ArtyBox needs a new proof too when the Wi-Fi under a VPN changes`() {
        val (vpn, home, cafe) = List(3) { Network() }
        val connectivity = ConnectivityManager().apply {
            activeNetwork = vpn
            allNetworks = arrayOf(vpn, home)
        }
        val gate = newArtyBoxGate(ConnectedPhone(connectivity), ArtyConfig("http://127.0.0.1:${server.localPort}", "test-key"))
        repeat(2) { assertTrue(gate.mayShareKey()) }
        assertEquals(listOf("/v1/identity"), asked)
        connectivity.allNetworks = arrayOf(vpn, cafe)
        assertTrue(gate.mayShareKey())
        assertEquals(listOf("/v1/identity", "/v1/identity"), asked)
    }

    @Test
    fun `ArtyBox writes nothing before its gate let the connection through`() {
        val screen = File("src/main/kotlin/app/arty/ui/ArtyBoxScreen.kt").readText()
        assertTrue("remember(config) { newArtyBoxGate(context, config) }" in screen)
        val fetch = screen.substringAfter("private fun fetchWithHeaders(").substringBefore("\n    }\n")
        assertTrue("outputStream" in fetch.substringAfter("gate.connect(connection)"))
        assertFalse("outputStream" in fetch.substringBefore("gate.connect(connection)"))
    }

    @Test
    fun `ArtyBox asks its gate before the key, follows no redirect and hangs up only on an answer it doesn't pass on`() {
        val screen = File("src/main/kotlin/app/arty/ui/ArtyBoxScreen.kt").readText()
        val intercept = screen.substringAfter("override fun shouldInterceptRequest(").substringBefore("\n    }\n")
        val closed = "        if (!gate.mayShareKey()) {\n            onGateClosed()\n            return errorResponse(gate.problem.orEmpty())\n        }\n"
        assertTrue("fetchWithHeaders(" in intercept.substringAfter(closed, ""))
        assertTrue("gate.againIfOvertaken {\n                fetchWithHeaders(" in intercept)
        assertTrue("        } catch (error: ArtyException) {\n            if (gate.problem != null) onGateClosed()\n" in intercept)
        assertEquals(2, screen.split("= fetchWithHeaders(", "            fetchWithHeaders(").size)
        val fetch = screen.substringAfter("private fun fetchWithHeaders(").substringBefore("\n    }\n")
        assertTrue("connection.instanceFollowRedirects = false\n" in fetch.substringBefore("gate.connect(connection)"))
        assertEquals(1, fetch.split("disconnect()").size - 1)
        val notPassed = fetch.substringAfter("if (ArtyBoxLink.passableStatus(status) != status) {").substringBefore("\n        }\n")
        assertTrue("connection.disconnect()\n            return errorResponse(" in notPassed)
    }

    @Test
    fun `no part of the app makes a client that doesn't know the networks`() {
        val makers = File("src/main/kotlin").walk().filter { it.isFile && Regex("""\bArtyClient\(""") in it.readText() }.map { it.name }.toList()
        assertEquals(listOf("ArtyClients.kt"), makers)
    }
}
