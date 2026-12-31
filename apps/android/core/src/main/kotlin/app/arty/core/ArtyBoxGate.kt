package app.arty.core

import java.net.HttpURLConnection

class ArtyBoxGate(
    private val needsProof: Boolean,
    private val prove: () -> Unit,
    private val clockMs: () -> Long = { System.nanoTime() / NANOS_PER_MILLI },
    private val lifetimeMs: Long = ArtyClient.IDENTITY_PROOF_LIFETIME_MS,
    private val networkNow: () -> Any? = { null },
) {
    private class Proof(val atMs: Long, val network: Any?)

    private var proof: Proof? = null

    @Volatile
    var problem: String? = null
        private set

    @Synchronized
    fun confirm(): Boolean {
        if (problem != null) return false
        if (!needsProof) return true
        return try {
            val network = networkNow()
            prove()
            proof = Proof(clockMs(), network)
            true
        } catch (error: ArtyException) {
            proof = null
            problem = error.message.orEmpty().ifBlank { NOT_PROVEN }
            false
        }
    }

    @Synchronized
    fun networkChanged() {
        proof = null
    }

    @Synchronized
    fun mayShareKey(): Boolean {
        if (problem != null) return false
        if (!needsProof) return true
        val inUse = proof?.takeIf { clockMs() - it.atMs < lifetimeMs && it.network == networkNow() }
        return inUse != null || confirm()
    }

    fun connect(connection: HttpURLConnection) {
        if (!needsProof) return connection.connect()
        val madeUnder = proofInUse()
        KnownNetworks.useOnlyOnce(connection)
        try {
            connection.connect()
            refuseUnlessStillProven(madeUnder)
        } catch (error: Exception) {
            connection.disconnect()
            throw error
        }
    }

    fun <T> againIfOvertaken(send: () -> T): T = try {
        send()
    } catch (error: ArtyException) {
        val wasOvertaken = error.neverSent && error.message == KnownNetworks.CHANGED
        if (!wasOvertaken || !mayShareKey()) throw error
        send()
    }

    @Synchronized
    private fun proofInUse(): Proof? = proof

    @Synchronized
    private fun refuseUnlessStillProven(madeUnder: Proof?) {
        val known = proof
        if (known == null || known !== madeUnder) throw ArtyException(0, problem ?: KnownNetworks.CHANGED, neverSent = true)
        KnownNetworks.refuseUnlessSame(known.network, networkNow())
    }

    private companion object {
        const val NANOS_PER_MILLI = 1_000_000L
        const val NOT_PROVEN = "Arty's brain could not prove it is your Arty, so ArtyBox stopped sending the key."
    }
}
