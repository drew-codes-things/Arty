package app.arty.core

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ArtyBoxGateTest {
    private var now = 1_000L
    private var proofs = 0
    private var proves = true
    private var network: Any? = "home"
    private var whileProving: () -> Unit = {}

    private fun gate(plainHttp: Boolean = true) = ArtyBoxGate(
        needsProof = plainHttp,
        clockMs = { now },
        prove = {
            proofs += 1
            whileProving()
            if (!proves) throw ArtyException(ArtyClient.IDENTITY_NOT_PROVEN, "The server isn't your Arty.")
        },
        networkNow = { network },
    )

    private class Line(private val onConnect: () -> Unit = {}) : HttpURLConnection(URI("http://127.0.0.1").toURL()) {
        var isConnected = false
        var isHungUp = false
        override fun connect() {
            isConnected = true
            onConnect()
        }

        override fun disconnect() {
            isHungUp = true
        }

        override fun usingProxy() = false
    }

    @Test
    fun aProvenBrainGetsTheKeyUntilTheProofIsAsOldAsTheAppsInterval() {
        val gate = gate()
        assertTrue(gate.confirm())
        assertTrue(gate.mayShareKey())
        assertEquals(1, proofs)
        now += ArtyClient.IDENTITY_PROOF_LIFETIME_MS - 1
        assertTrue(gate.mayShareKey())
        assertEquals(1, proofs)
        now += 1
        assertTrue(gate.mayShareKey())
        assertEquals(2, proofs)
    }

    @Test
    fun aNetworkChangeForcesANewProofBeforeTheNextKey() {
        val gate = gate()
        gate.confirm()
        gate.networkChanged()
        proves = false
        assertFalse(gate.mayShareKey())
        assertEquals("The server isn't your Arty.", gate.problem)
    }

    @Test
    fun onceTheBrainFailsTheKeyStaysWithheld() {
        val gate = gate()
        proves = false
        assertFalse(gate.confirm())
        proves = true
        now += ArtyClient.IDENTITY_PROOF_LIFETIME_MS
        assertFalse(gate.mayShareKey())
        gate.networkChanged()
        assertFalse(gate.mayShareKey())
        assertEquals(1, proofs)
    }

    @Test
    fun anUnreachableBrainIsAFailureToo() {
        val gate = ArtyBoxGate(needsProof = true, clockMs = { now }, prove = { throw ArtyException(0, "Can't reach Arty.") })
        assertFalse(gate.confirm())
        assertEquals("Can't reach Arty.", gate.problem)
    }

    @Test
    fun anHttpsBrainNeedsNoProof() {
        val gate = gate(plainHttp = false)
        assertTrue(gate.confirm())
        gate.networkChanged()
        assertTrue(gate.mayShareKey())
        assertEquals(0, proofs)
        assertNull(gate.problem)
    }

    @Test
    fun theFirstUseProvesEvenWithoutConfirm() {
        val gate = gate()
        assertTrue(gate.mayShareKey())
        assertEquals(1, proofs)
    }

    @Test
    fun anotherNetworkNeedsANewProofWithoutAnyoneTellingTheGate() {
        val gate = gate()
        gate.confirm()
        network = "cafe"
        assertTrue(gate.mayShareKey())
        assertEquals(2, proofs)
        assertTrue(gate.mayShareKey())
        assertEquals(2, proofs)
        network = "street"
        proves = false
        assertFalse(gate.mayShareKey())
    }

    @Test
    fun aConnectionIsOnlyUsedOnTheNetworkOfTheProofAndOnlyOnce() {
        val gate = gate()
        gate.confirm()
        val line = Line()
        gate.connect(line)
        assertTrue(line.isConnected)
        assertEquals("close", line.getRequestProperty("Connection"))
        val moved = assertFailsWith<ArtyException> { gate.connect(Line { network = "cafe" }) }
        assertTrue(moved.neverSent)
        assertEquals(KnownNetworks.CHANGED, moved.message)
    }

    @Test
    fun aNetworkThatChangesDuringTheProofMakesItWorthless() {
        val gate = gate()
        whileProving = { network = "cafe" }
        gate.confirm()
        assertFailsWith<ArtyException> { gate.connect(Line()) }
        whileProving = {}
        assertTrue(gate.mayShareKey())
        assertEquals(2, proofs)
        gate.connect(Line())
    }

    @Test
    fun aConnectionMadeUnderAnOlderProofIsRefusedAlsoOnTheSameNetwork() {
        val gate = gate()
        gate.confirm()
        val renewed = Line { assertTrue(gate.confirm()) }
        assertTrue(assertFailsWith<ArtyException> { gate.connect(renewed) }.neverSent)
        gate.networkChanged()
        val provenTooLate = Line { assertTrue(gate.confirm()) }
        assertFailsWith<ArtyException> { gate.connect(provenTooLate) }
        assertTrue(renewed.isHungUp && provenTooLate.isHungUp)
    }

    @Test
    fun aRequestOvertakenByANewerProofGoesOutOnAFreshConnection() {
        val gate = gate()
        gate.confirm()
        val overtaken = Line {
            now += ArtyClient.IDENTITY_PROOF_LIFETIME_MS
            assertTrue(gate.mayShareKey())
        }
        val fresh = Line()
        val lines = listOf(overtaken, fresh).iterator()
        assertEquals("answer", gate.againIfOvertaken { gate.connect(lines.next()).let { "answer" } })
        assertTrue(overtaken.isHungUp && fresh.isConnected && !fresh.isHungUp)
        assertEquals(2, proofs)
    }

    @Test
    fun aRequestIsTriedAgainOnlyOnceAndOnlyWhenItWasOvertaken() {
        val gate = gate()
        gate.confirm()
        var tries = 0
        assertFailsWith<ArtyException> { gate.againIfOvertaken { tries += 1; gate.connect(Line { gate.confirm() }) } }
        assertEquals(2, tries)
        for (other in listOf(IOException("cut off"), ArtyException(0, KnownNetworks.CHANGED), ArtyException(0, KnownNetworks.UNREADABLE, neverSent = true))) {
            tries = 0
            assertEquals(other, assertFailsWith<Exception> { gate.againIfOvertaken { tries += 1; throw other } })
            assertEquals(1, tries)
        }
    }

    @Test
    fun aRequestIsNotTriedAgainWhenTheBrainCannotProveItselfAnyMore() {
        val gate = gate()
        gate.confirm()
        var tries = 0
        assertFailsWith<ArtyException> {
            gate.againIfOvertaken {
                tries += 1
                gate.connect(Line { network = "cafe"; proves = false })
            }
        }
        assertEquals(1, tries)
        assertEquals("The server isn't your Arty.", gate.problem)
    }

    @Test
    fun onlyAConnectionThatWasRefusedOrFailedIsHungUp() {
        val gate = gate()
        gate.confirm()
        val allowed = Line()
        gate.connect(allowed)
        assertFalse(allowed.isHungUp)
        val failed = Line { throw IOException("no way there") }
        assertFailsWith<IOException> { gate.connect(failed) }
        assertTrue(failed.isHungUp)
        val moved = Line { network = "cafe" }
        assertFailsWith<ArtyException> { gate.connect(moved) }
        assertTrue(moved.isHungUp)
    }

    @Test
    fun aGateThatClosedLetsNoConnectionThrough() {
        val gate = gate()
        proves = false
        gate.confirm()
        assertEquals("The server isn't your Arty.", assertFailsWith<ArtyException> { gate.connect(Line()) }.message)
    }

    @Test
    fun anHttpsBrainMayUseAConnectionAgainOnAnyNetwork() {
        val gate = gate(plainHttp = false)
        val line = Line { network = "cafe" }
        gate.connect(line)
        assertNull(line.getRequestProperty("Connection"))
    }

    @Test
    fun networksThatCannotBeReadAreNamedAsTheReason() {
        val gate = gate()
        network = UnreadableNetworks()
        gate.confirm()
        assertEquals(KnownNetworks.UNREADABLE, assertFailsWith<ArtyException> { gate.connect(Line()) }.message)
    }
}
