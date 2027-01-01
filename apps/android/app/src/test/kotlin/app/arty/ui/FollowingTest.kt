package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class FollowingTest {
    @Test
    fun `a chat somebody scrolls in or reads a step of is left where it is`() {
        val following = Following()
        assertTrue(following.isOn)
        following.dragged(isDragged = true, isAtTheEnd = true)
        assertFalse(following.isOn)
        following.dragged(isDragged = false, isAtTheEnd = false)
        assertFalse(following.isOn)
    }

    @Test
    fun `it is followed again at its end or when asked`() {
        val following = Following()
        following.pause()
        following.dragged(isDragged = false, isAtTheEnd = true)
        assertTrue(following.isOn)
        following.pause()
        following.resume()
        assertTrue(following.isOn)
    }

    @Test
    fun `a session keeps its newest line in sight when the bar below grows, and offers a jump only when there is more below`() {
        val session = File("src/main/kotlin/app/arty/ui/ComputersScreen.kt").readText().substringAfter("fun SessionView(").substringBefore("\n}\n")
        assertTrue("LaunchedEffect(listHeight) { if (following.isOn && !showJump) follow += 1 }" in session)
        assertTrue("JumpToLatest(showJump && !atBottom," in session)
    }

    @Test
    fun `opening a step holds the chat still and closing it follows again`() {
        val following = Following()
        following.unfolded(setOf("t1"), isAtTheEnd = false)
        assertFalse(following.isOn)
        following.unfolded(setOf("t1", "t1/3"), isAtTheEnd = false)
        assertFalse(following.isOn)
        following.unfolded(setOf("t1"), isAtTheEnd = false)
        assertFalse(following.isOn)
        following.unfolded(emptySet(), isAtTheEnd = false)
        assertTrue(following.isOn)
    }

    @Test
    fun `closing the list counts as closing the steps inside it`() {
        val following = Following()
        following.unfolded(setOf("t1"), isAtTheEnd = false)
        following.unfolded(setOf("t1", "t1/3", "t1/3/0/asked"), isAtTheEnd = false)
        following.unfolded(setOf("t1/3", "t1/3/0/asked"), isAtTheEnd = false)
        assertTrue(following.isOn)
    }

    @Test
    fun `closing one step at the end follows again although its list stays open`() {
        val following = Following()
        following.unfolded(setOf("t1"), isAtTheEnd = false)
        following.unfolded(setOf("t1", "t1/3"), isAtTheEnd = false)
        following.unfolded(setOf("t1"), isAtTheEnd = true)
        assertTrue(following.isOn)
        following.unfolded(setOf("t1", "t1/4"), isAtTheEnd = true)
        assertFalse(following.isOn)
    }

    @Test
    fun `closing a step does not pull back somebody who had scrolled away`() {
        val following = Following()
        following.unfolded(setOf("t1"), isAtTheEnd = false)
        following.dragged(isDragged = true, isAtTheEnd = false)
        following.unfolded(emptySet(), isAtTheEnd = false)
        assertFalse(following.isOn)
    }

    @Test
    fun `at the end a new question is always gone to, and nothing else while a step is read`() {
        val following = Following()
        assertTrue(following.goesAlong(isAtTheEnd = true, hasNewQuestion = false))
        assertFalse(following.goesAlong(isAtTheEnd = false, hasNewQuestion = true))
        following.pause()
        assertFalse(following.goesAlong(isAtTheEnd = true, hasNewQuestion = false))
        assertTrue(following.goesAlong(isAtTheEnd = true, hasNewQuestion = true))
        assertTrue(following.goesAlong(isAtTheEnd = true, hasNewQuestion = false))
    }

    @Test
    fun `a question is in sight when half of it, or half the screen of it, shows`() {
        assertFalse(isInSight(null, 0, 1_000))
        assertTrue(isInSight(Stretch(700, 300), 0, 1_000))
        assertFalse(isInSight(Stretch(900, 300), 0, 1_000))
        assertTrue(isInSight(Stretch(-2_000, 2_600), 0, 1_000))
        assertFalse(isInSight(Stretch(-290, 300), 0, 1_000))
        assertFalse(isInSight(Stretch(1_200, 300), 0, 1_000))
    }

    private val session = functionOf("ComputersScreen.kt", "SessionView")

    private fun functionOf(file: String, name: String) =
        File("src/main/kotlin/app/arty/ui/$file").readText().substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `the end of a movement of the list is looked at, not only the lifted finger`() {
        val watched = functionOf("Following.kt", "rememberFollowing")
        assertTrue("LaunchedEffect(isDragged, isMoving) { if (isDragged || !isMoving) following.dragged(isDragged, isAtTheEnd = !list.canScrollForward) }" in watched)
        assertTrue("following.unfolded(unfolded.keys, isAtTheEnd = !list.canScrollForward)" in watched)
    }

    @Test
    fun `a session goes along by the rule, and a jump follows again`() {
        assertTrue("val hasNewQuestion = open.any { it.requestId !in asked }" in session)
        assertTrue("if (following.goesAlong(wasAtBottom, hasNewQuestion)) follow += 1 else showJump = true" in session)
        assertTrue(Regex("val goToTheEnd = \\{\\s+following.resume\\(\\)\\s+follow \\+= 1\\s+}").containsMatchIn(session))
    }

    @Test
    fun `a question out of sight is announced and one tap goes to it`() {
        assertTrue("val isQuestionAway = asking.isNotEmpty() && !isAskingInSight" in session)
        assertTrue("QuestionAway(isQuestionAway, atTheFoot, goToTheQuestion)" in session)
        val button = functionOf("ComputersScreen.kt", "QuestionAway")
        assertTrue("ArtyButton(onClick = onClick" in button && "LiveRegionMode.Assertive" in button && "heightIn(min = 48.dp)" in button)
        assertTrue("if (visible) delay(QUESTION_AWAY_AFTER_MS)\n        isShown = visible" in button && "if (visible && isShown) ArtyButton(" in button)
        assertTrue("QUESTION_AWAY_AFTER_MS = 300L" in File("src/main/kotlin/app/arty/ui/ComputersScreen.kt").readText())
    }

    @Test
    fun `the chat announces a question that waits off screen with the same button, and the tap goes to its end`() {
        val list = functionOf("ChatScreen.kt", "MessageList")
        assertTrue("val isAsking = vm.thinkingSince == null && messages.lastOrNull()?.waitsForAnOk == true" in list)
        assertTrue("val onEndSeen = { isSeen: Boolean -> isQuestionSeen = isSeen }.takeIf { isAsking && index == messages.lastIndex }" in list)
        assertTrue(Regex("""QuestionAway\(isAsking && !isQuestionSeen, [^\n]+\) \{\s+following\.resume\(\)\s+scope\.launch \{ listState\.goToTheEnd\(itemCount\) }""").containsMatchIn(list))
        assertTrue("MarkdownText(message.content, if (onEndSeen == null) Modifier else Modifier.endWatched(onEndSeen))" in functionOf("ChatScreen.kt", "ArtyMessage"))
        assertTrue(Regex("""scrollToItem\(items - 1\)\s+scrollBy\(END_NUDGE_PX\)""").containsMatchIn(functionOf("Following.kt", "LazyListState.goToTheEnd")))
    }

    @Test
    fun `a message for a computer is never cut, and one that is too long can't be sent`() {
        assertFalse(".take(" in session)
        assertTrue("onValueChange = box::edit," in session && "val tooLong = RemoteView.tooLongNote(draft)" in session)
        assertTrue("if (text.isEmpty() || ended || tooLong != null) return" in session)
        assertTrue("ArtyButton(onClick = ::send, enabled = !ended && tooLong == null && !box.isSending)" in session && "if (tooLong != null) Text(tooLong" in session)
    }

    @Test
    fun `a session that has ended asks nobody to shorten a message that can't be sent any more`() {
        assertTrue("val tooLong = RemoteView.tooLongNote(draft).takeUnless { ended }" in session)
        assertTrue(session.indexOf("var ended by") in 0 until session.indexOf("val tooLong ="))
    }

    @Test
    fun `every question is a card of its own, found by its key`() {
        assertTrue("key = { \"${'$'}ASK_KEY${'$'}{it.requestId}\" }" in session)
        assertTrue("startsWith(ASK_KEY)" in session)
        assertTrue("riseIn(arrivals, \"${'$'}ASK_KEY${'$'}{request.requestId}\")" in session)
    }

    @Test
    fun `the line about a waiting question goes to it with one tap and makes room for it`() {
        assertTrue(Regex("""val goToTheQuestion = \{\s+focus\.clearFocus\(\)\s+goToTheEnd\(\)\s+}""").containsMatchIn(session))
        assertTrue("ActivityLine(activity, onShowQuestion = goToTheQuestion.takeIf { asking.isNotEmpty() })" in session)
        assertTrue("val isCramped = asking.isNotEmpty() && room < with(density) { (ROOM_FOR_ALL * fontScale).toPx() }" in session)
        assertTrue("SessionHeader(details, connection, connected, isCramped, onBack)" in session && "maxLines = DRAFT_LINES" in session)
        assertTrue("if (isShort) Row(" in functionOf("ComputersScreen.kt", "SessionHeader"))
        assertTrue("heightIn(min = 48.dp).clickable(role = Role.Button, onClick = onShowQuestion)" in functionOf("ComputersScreen.kt", "ActivityLine"))
    }

    @Test
    fun `with little room the bar below gives way, so the question or its button keeps a place above it`() {
        assertTrue("val shortened = if (isCramped) Modifier.leavingRoomAbove(ROOM_FOR_THE_QUESTION * density.fontScale).verticalScroll(rememberScrollState()) else Modifier" in session)
        assertTrue("Column(Modifier.background(ArtyColors.Surface).then(shortened).padding(" in session)
        val bar = functionOf("ComputersScreen.kt", "Modifier.leavingRoomAbove")
        assertTrue("(limits.maxHeight - room.roundToPx()).coerceAtLeast(limits.maxHeight / HALF)" in bar && "bar.measure(limits.copy(maxHeight = most))" in bar)
    }

    @Test
    fun `a chat grows along only while it is followed`() {
        val list = functionOf("ChatScreen.kt", "MessageList")
        assertTrue("if (itemCount > 0 && following.isOn) listState.animateScrollToItem(itemCount - 1)" in list)
        assertEquals(1, Regex("following\\.isOn").findAll(list).count())
    }

    @Test
    fun `an empty chat can be scrolled and keeps its last suggestion whole when the keyboard takes the room`() {
        val empty = functionOf("ChatScreen.kt", "EmptyChat")
        assertTrue("Modifier.fillMaxSize().verticalScroll(rememberScrollState(), reverseScrolling = true).padding(24.dp)," in empty)
        assertTrue("verticalArrangement = Arrangement.Center," in empty)
    }
}
