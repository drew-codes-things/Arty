package app.arty.ui

import kotlin.test.Test
import kotlin.test.assertNotEquals

class ScrollTailTest {
    @Test
    fun `the finished reply changes the tail even when the item count stays the same`() {
        val whileThinking = ScrollTail.of("what is 6 times 7", thinking = true)
        val afterReply = ScrollTail.of("6 times 7 is 42.", thinking = false)
        assertNotEquals(whileThinking, afterReply)
    }

    @Test
    fun `a longer final reply changes the tail`() {
        assertNotEquals(ScrollTail.of("42", thinking = false), ScrollTail.of("42, the answer", thinking = false))
    }
}
