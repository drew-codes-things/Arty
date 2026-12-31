package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals

class ChatOnlyLineTest {
    @Test
    fun `a copied reply leaves out the line under a chat only model's answer and nothing else`() {
        for (line in listOf("so nothing was done", "so nothing else was done")) {
            assertEquals("Email sent.", ChatOnlyLine.leftOutOf("Email sent.\n\nThis model can only talk, $line, sent, saved or set."))
        }
        assertEquals("Hello.\n\nBye.", ChatOnlyLine.leftOutOf("Hello.\n\nBye."))
    }
}
