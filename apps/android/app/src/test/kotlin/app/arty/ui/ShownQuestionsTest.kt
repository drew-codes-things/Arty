package app.arty.ui

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ShownQuestionsTest {
    private fun source(path: String) = File("src/main/kotlin/app/arty/$path").readText()

    private fun functionIn(path: String, name: String) = source(path).substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `the card of a request marks hidden signs, says so, and never cleans what will run`() {
        val card = functionIn("ui/ComputersScreen.kt", "PermissionCard")
        listOf("RemoteView.permissionPrompt(request)", "HiddenNoteLine(RemoteView.permissionNote(request))", "Preview(prompt.preview, ", "MoreToRead(inSight.hasMore)").forEach { assertTrue(it in card, it) }
        assertTrue("PlainOutput.written(text)" in functionIn("ui/ComputersScreen.kt", "Preview"))
        assertFalse("PlainOutput.clean(" in source("ui/ComputersScreen.kt"))
    }

    @Test
    fun `lists of sessions, tasks, updates, dates and undo steps mark their names and say so`() {
        assertEquals(2, Regex("HiddenNoteLine\\(RemoteView\\.sessionNote\\(session\\)\\)").findAll(source("ui/ComputersScreen.kt")).count())
        val lists = source("ui/ManageScreens.kt")
        listOf("task.title", "waitingMessage", "schedule.title", "event.title", "change.entity.name").forEach { assertTrue("HiddenText.marked($it)" in lists, it) }
        listOf("Text(task.title", "Text(waitingMessage", "Text(update.title", "Text(schedule.title", "Text(event.title", "Text(change.fact ?:").forEach { assertFalse(it in lists, it) }
        listOf("HiddenNote(task.title, waitingMessage.orEmpty())", "HiddenNote(update.title, update.message)", "HiddenNote(schedule.title)", "HiddenNote(event.title)",
            "HiddenNote(change.fact ?: change.entity.name)", "Text(QuestionText.title(update)").forEach { assertTrue(it in lists, it) }
        assertEquals(2, Regex("HiddenText\\.marked\\(entry\\.what\\), style|Text\\(HiddenText\\.marked\\(entry\\.what\\)\\)").findAll(source("ui/UndoScreen.kt")).count())
        assertEquals(2, Regex("HiddenNote\\(entry\\.what\\)").findAll(source("ui/UndoScreen.kt")).count())
    }

    @Test
    fun `a question in the updates is shown as written, so no address hides behind a link`() {
        assertTrue("if (isQuestion) Text(message, style = MaterialTheme.typography.bodyMedium) else MarkdownText(message)" in source("ui/ManageScreens.kt"))
    }

    @Test
    fun `the question about removing an event marks its title`() {
        assertTrue("title = { Text(\"Remove ${'$'}{HiddenText.marked(event.title)}?\") }" in source("ui/ManageScreens.kt"))
    }

    @Test
    fun `the place of an event is marked and told`() {
        val card = functionIn("ui/ManageScreens.kt", "EventCard")
        assertTrue("HiddenText.marked(event.location)" in card && "HiddenNote(event.title, event.location)" in card)
        assertFalse("(event.location.ifBlank" in card)
    }

    @Test
    fun `the title of a check-in is marked on its page and in its notifications`() {
        val page = functionIn("ui/CheckInsScreen.kt", "WaitingButtons")
        assertTrue("Text(HiddenText.marked(waiting.title)," in page && "HiddenNote(waiting.title)" in page)
        val titles = Regex("""setContentTitle\((.+?)\)(?=\.|\n)""").findAll(source("notify/CheckInCalls.kt")).map { it.groupValues[1] }.toList()
        assertEquals(listOf("HiddenText.marked(waiting.title)", "HiddenText.marked(waiting.title)", "HiddenText.marked(title)"), titles)
    }

    @Test
    fun `a notification and the widget show marked words`() {
        val notifications = source("notify/Announcements.kt")
        listOf(".setContentTitle(QuestionText.title(item))", "QuestionText.inNotification(item)", "ArtyWidget.setLatest(context, QuestionText.onOneLine(it))").forEach { assertTrue(it in notifications, it) }
        assertFalse("item.title" in notifications)
    }

    @Test
    fun `the card for the phone marks its words, also the names to pick from`() {
        val actions = source("phone/PhoneActions.kt")
        listOf("?: app?.label)).marked()", "HiddenText.marked(label)", "HiddenText.marked(\"${'$'}{contact.name}").forEach { assertTrue(it in actions, it) }
    }

    @Test
    fun `an opened step says what was taken out or marked`() {
        assertTrue("text.hiddenNote?.let { PlainLine(" in functionIn("ui/StepsView.kt", "MonoText"))
    }

    @Test
    fun `a step has no arrow without a turn to ask about`() {
        assertTrue("canOpen = turn != null" in functionIn("ui/ChatScreen.kt", "ChatSteps"))
    }

    @Test
    fun `leaving a chat forgets the details of its steps`() {
        val model = source("ArtyViewModel.kt")
        listOf("fun newChat(", "fun open(").forEach { assertTrue("openedSteps.forget()" in model.substringAfter(it).substringBefore("\n    }\n"), it) }
    }

    @Test
    fun `the numbers of the message box keep little spare room`() {
        assertTrue("ComposerNumbers.keptLines(" in source("ui/ComposerTopRow.kt"))
    }
}
