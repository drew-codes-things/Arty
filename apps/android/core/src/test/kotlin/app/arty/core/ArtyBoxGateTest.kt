package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ArtyBoxGateTest {
    private var now = 1_000L
    private var proofs = 0
    private var proves = true

    private fun gate(plainHttp: Boolean = true) = ArtyBoxGate(
        needsProof = plainHttp,
        clockMs = { now },
        prove = {
            proofs += 1
            if (!proves) throw ArtyException(ArtyClient.IDENTITY_NOT_PROVEN, "The server isn't your Arty.")
        },
    )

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
}
