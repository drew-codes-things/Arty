package app.arty.core

import java.security.SecureRandom

class HeldBodies(private val clockMs: () -> Long = { System.nanoTime() / NANOS_PER_MILLI }) {
    private class Held(val body: String, val heldAtMs: Long)

    private val random = SecureRandom()
    private val bodies = LinkedHashMap<String, Held>()

    @Synchronized
    fun hold(body: String): String {
        if (body.length > MAX_BODY_CHARS) return ""
        dropExpired()
        while (bodies.size >= MAX_HELD) bodies.remove(bodies.keys.first())
        val id = newId()
        bodies[id] = Held(body, clockMs())
        return id
    }

    @Synchronized
    fun take(id: String?): String? {
        if (id.isNullOrEmpty()) return null
        dropExpired()
        return bodies.remove(id)?.body
    }

    private fun dropExpired() {
        val now = clockMs()
        bodies.entries.removeAll { now - it.value.heldAtMs > LIFETIME_MS }
    }

    private fun newId(): String {
        val bytes = ByteArray(ID_BYTES)
        random.nextBytes(bytes)
        return bytes.joinToString("") { "%02x".format(it) }
    }

    companion object {
        const val MAX_BODY_CHARS = 1_000_000
        const val MAX_HELD = 8
        const val LIFETIME_MS = 60_000L
        private const val ID_BYTES = 16
        private const val NANOS_PER_MILLI = 1_000_000L
    }
}
