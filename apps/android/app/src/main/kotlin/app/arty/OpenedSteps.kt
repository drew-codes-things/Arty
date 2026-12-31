package app.arty

import androidx.compose.runtime.mutableStateMapOf
import app.arty.core.ArtyException
import app.arty.core.ReplyStep
import app.arty.core.StepOpened
import app.arty.core.TurnAddress
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class OpenedSteps(
    private val fetchStep: (TurnAddress, Long) -> StepOpened,
    private val fetchSentences: (TurnAddress) -> Map<Long, String>,
    private val background: CoroutineDispatcher = Dispatchers.IO,
) {
    private data class Seen(val step: ReplyStep, val opened: StepOpened)

    private val steps = mutableStateMapOf<Pair<TurnAddress, Long>, Seen>()
    private val sentences = mutableStateMapOf<TurnAddress, Map<Long, String>>()

    fun of(turn: TurnAddress, step: ReplyStep): StepOpened = steps[turn to step.id]?.opened ?: StepOpened.Loading

    fun sentencesOf(turn: TurnAddress?): Map<Long, String> = sentences[turn].orEmpty()

    suspend fun load(turn: TurnAddress, step: ReplyStep) {
        val known = steps[turn to step.id]
        if (known?.step == step && known.opened is StepOpened.Shown) return
        if (known?.opened == StepOpened.NotLoaded) steps[turn to step.id] = Seen(step, StepOpened.Loading)
        val opened = try {
            withContext(background) { fetchStep(turn, step.id) }
        } catch (error: ArtyException) {
            StepOpened.NotLoaded
        }
        steps[turn to step.id] = Seen(step, opened)
    }

    suspend fun loadSentences(turn: TurnAddress) {
        val read = try {
            withContext(background) { fetchSentences(turn) }
        } catch (error: ArtyException) {
            return
        }
        sentences[turn] = read
    }

    fun forget() {
        steps.clear()
        sentences.clear()
    }
}
