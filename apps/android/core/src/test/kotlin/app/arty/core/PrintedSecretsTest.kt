package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals

class PrintedSecretsTest {
    private val address = "https://arty.example.com"

    @Test
    fun `a connection prints its address and none of its keys`() {
        assertEquals("ArtyConfig($address)", ArtyConfig(address, "the-key", "the-id", "the-secret").toString())
    }

    @Test
    fun `a scanned code prints its address and nothing that opens Arty`() {
        val keys = SetupCode(address, "the-key", "the-id", "the-secret")
        val link = LinkCode(address, "the-offer", "the-code", "http://arty.local")
        assertEquals("Keys(code=SetupCode($address))", ScannedCode.Keys(keys).toString())
        assertEquals("Link(code=LinkCode($address))", ScannedCode.Link(link).toString())
    }

    @Test
    fun `a password typed into Arty's PC is not printed`() {
        assertEquals("[PcEvent(text), PcEvent(key)]", listOf(PcEvent.text("the-password"), PcEvent.keys("a")).toString())
    }
}
