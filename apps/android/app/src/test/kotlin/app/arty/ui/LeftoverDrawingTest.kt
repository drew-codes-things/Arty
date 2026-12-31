package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class LeftoverDrawingTest {
    private val sources = File("src/main/kotlin").walk().filter { it.extension == "kt" }.toList()

    @Test
    fun `an item that has left a list is not kept painted to fade out`() {
        val arrival = File("src/main/kotlin/app/arty/ui/Controls.kt").readText()
            .substringAfter("fun Modifier.arrival(").substringBefore(".riseIn(")
        assertTrue("fadeOutSpec = null" in arrival)
        assertTrue("placementSpec = ArtyMotion.quick()" in arrival)
    }

    @Test
    fun `every list takes its item animation from arrival`() {
        val animating = Regex("\\banimate(Item|ItemPlacement)\\(")
        val calls = sources.flatMap { file -> animating.findAll(file.readText()).map { file.name }.toList() }
        assertEquals(listOf("Controls.kt"), calls)
    }

    @Test
    fun `a running reply and its answer are one item, so none leaves the chat`() {
        val chat = File("src/main/kotlin/app/arty/ui/ChatScreen.kt").readText().substringAfter("fun MessageList(").substringBefore("\n}\n")
        assertEquals(1, Regex("\\bitems?\\(").findAll(chat).count())
        assertTrue("items(itemCount, key = { messageKey(chatId, it) })" in chat)
        assertTrue("val itemCount = messages.size + if (vm.thinkingSince != null) 1 else 0" in chat)
    }

    @Test
    fun `steps open and close without a layer that fades or slides`() {
        val moving = Regex("AnimatedVisibility|AnimatedContent|Crossfade|animateContentSize|\\.arrival\\(")
        val view = File("src/main/kotlin/app/arty/ui/StepsView.kt").readText()
        val chat = File("src/main/kotlin/app/arty/ui/ChatScreen.kt").readText().substringAfter("fun MessageList(").substringBefore("fun messageKey(")
        val session = File("src/main/kotlin/app/arty/ui/ComputersScreen.kt").readText().let { it.substringAfter("fun SessionView(").substringBefore("fun JumpToLatest(") + it.substringAfter("fun TranscriptItemView(") }
        assertEquals(emptyList(), listOf(view, chat, session).flatMap { source -> moving.findAll(source).map { it.value } })
    }
}
