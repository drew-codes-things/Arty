package app.arty.core

class ArtyBoxGate(
    private val needsProof: Boolean,
    private val prove: () -> Unit,
    private val clockMs: () -> Long = { System.nanoTime() / NANOS_PER_MILLI },
    private val lifetimeMs: Long = ArtyClient.IDENTITY_PROOF_LIFETIME_MS,
) {
    private var provenAtMs: Long? = null

    @Volatile
    var problem: String? = null
        private set

    @Synchronized
    fun confirm(): Boolean {
        if (problem != null) return false
        if (!needsProof) return true
        return try {
            prove()
            provenAtMs = clockMs()
            true
        } catch (error: ArtyException) {
            provenAtMs = null
            problem = error.message.orEmpty().ifBlank { NOT_PROVEN }
            false
        }
    }

    @Synchronized
    fun networkChanged() {
        provenAtMs = null
    }

    @Synchronized
    fun mayShareKey(): Boolean {
        if (problem != null) return false
        if (!needsProof) return true
        val provenAt = provenAtMs
        if (provenAt != null && clockMs() - provenAt < lifetimeMs) return true
        return confirm()
    }

    private companion object {
        const val NANOS_PER_MILLI = 1_000_000L
        const val NOT_PROVEN = "Arty's brain could not prove it is your Arty, so ArtyBox stopped sending the key."
    }
}
