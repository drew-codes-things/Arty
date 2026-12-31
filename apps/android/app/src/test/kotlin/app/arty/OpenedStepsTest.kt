package app.arty

import app.arty.core.ArtyException
import app.arty.core.ReplyStep
import app.arty.core.StepOpened
import app.arty.core.StepState
import app.arty.core.TurnAddress
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlin.test.Test
import kotlin.test.assertEquals

class OpenedStepsTest {
    private val turn = TurnAddress.of("chat", "turn")!!
    private val running = ReplyStep(5, "code", "Running a command", StepState.RUNNING, opens = true)
    private val done = running.copy(label = "Ran a command", state = StepState.DONE)
    private val asked = mutableListOf<Long>()
    private var answer: () -> StepOpened = { StepOpened.Shown(emptyList()) }
    private var sentences: () -> Map<Long, String> = { mapOf(5L to "Ran a command with ls") }
    private val opened = OpenedSteps({ _, id -> asked += id; answer() }, { sentences() }, Dispatchers.Unconfined)

    @Test
    fun `a step loads, shows and is not asked for again until it changes`() = runBlocking {
        assertEquals(StepOpened.Loading, opened.of(turn, running))
        opened.load(turn, running)
        opened.load(turn, running)
        assertEquals(StepOpened.Shown(emptyList()), opened.of(turn, running))
        assertEquals(listOf(5L), asked)
        opened.load(turn, done)
        assertEquals(listOf(5L, 5L), asked)
    }

    @Test
    fun `what was shown stays while the finished step is on its way`() = runBlocking {
        opened.load(turn, running)
        answer = {
            assertEquals(StepOpened.Shown(emptyList()), opened.of(turn, done))
            StepOpened.NotKept
        }
        opened.load(turn, done)
        assertEquals(StepOpened.NotKept, opened.of(turn, done))
    }

    @Test
    fun `a step that could not be loaded says loading again on the next try`() = runBlocking {
        answer = { throw ArtyException(500, "no") }
        opened.load(turn, done)
        assertEquals(StepOpened.NotLoaded, opened.of(turn, done))
        answer = {
            assertEquals(StepOpened.Loading, opened.of(turn, done))
            StepOpened.Shown(emptyList())
        }
        opened.load(turn, done)
        assertEquals(StepOpened.Shown(emptyList()), opened.of(turn, done))
    }

    @Test
    fun `sentences outlive a failed read and nothing outlives forgetting`() = runBlocking {
        opened.loadSentences(turn)
        sentences = { throw ArtyException(500, "no") }
        opened.loadSentences(turn)
        assertEquals("Ran a command with ls", opened.sentencesOf(turn)[5])
        opened.load(turn, done)
        opened.forget()
        assertEquals(emptyMap(), opened.sentencesOf(turn))
        assertEquals(StepOpened.Loading, opened.of(turn, done))
    }
}
