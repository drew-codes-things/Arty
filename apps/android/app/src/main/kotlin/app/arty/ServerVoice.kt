package app.arty

import app.arty.core.SpeechPieces
import app.arty.core.Spoken
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference

private const val LOOK_AGAIN_MS = 100L

suspend fun <T> untilStopped(work: (onOpen: (close: () -> Unit) -> Unit) -> T): T = coroutineScope {
    val opened = AtomicReference<() -> Unit>()
    val working = async(Dispatchers.IO) { work(opened::set) }
    try {
        working.await()
    } catch (stop: CancellationException) {
        withContext(NonCancellable + Dispatchers.IO) { opened.get()?.invoke() }
        throw stop
    }
}

class ServerVoice(
    private val scope: CoroutineScope,
    private val fetch: suspend (text: String, answer: String) -> ByteArray?,
    private val play: suspend (wav: ByteArray) -> Boolean,
    private val sayOnThePhone: (utterance: String, spoken: Spoken) -> Unit,
    private val isPhoneSpeaking: () -> Boolean,
    private val finished: (utterance: String) -> Unit,
) {
    private class Piece(val text: String, val utterance: String, val isItsEnd: Boolean)

    private class Answer {
        val name: String = UUID.randomUUID().toString()
        val parts = mutableListOf<Pair<String, Spoken>>()
        val pieces = mutableListOf<Piece>()
        var next = 0
        var isOnThePhone = false
        var isBeingSaid = false

        fun add(utterance: String, spoken: Spoken, words: String) {
            parts += utterance to spoken
            val texts = SpeechPieces.of(words, pieces.isEmpty()).ifEmpty { listOf("") }
            texts.forEachIndexed { place, text -> pieces += Piece(text, utterance, place == texts.lastIndex) }
        }
    }

    private val jobs = mutableListOf<Job>()
    private var answer: Answer? = null

    fun say(utterance: String, spoken: Spoken, words: String, isNewAnswer: Boolean) {
        val current = answer?.takeUnless { isNewAnswer } ?: Answer().also { answer = it }
        current.add(utterance, spoken, words)
        if (current.isOnThePhone) return sayOnThePhone(utterance, spoken)
        if (current.isBeingSaid) return
        current.isBeingSaid = true
        jobs.removeAll { it.isCompleted }
        val before = jobs.lastOrNull()
        jobs += scope.launch {
            before?.join()
            while (isPhoneSpeaking()) delay(LOOK_AGAIN_MS)
            sayAll(current)
            current.isBeingSaid = false
        }
    }

    fun stop() {
        jobs.forEach { it.cancel() }
        jobs.clear()
        answer = null
    }

    private suspend fun sayAll(answer: Answer) = coroutineScope {
        var ahead: Deferred<ByteArray?>? = null
        while (answer.next < answer.pieces.size) {
            val piece = answer.pieces[answer.next]
            val sound = if (piece.text.isEmpty()) null else (ahead ?: ask(answer, piece)).await() ?: return@coroutineScope giveToThePhone(answer)
            ahead = null
            answer.next += 1
            ahead = answer.pieces.getOrNull(answer.next)?.takeIf { it.text.isNotEmpty() }?.let { ask(answer, it) }
            if (sound != null && !play(sound)) {
                ahead?.cancel()
                answer.next -= 1
                return@coroutineScope giveToThePhone(answer)
            }
            if (piece.isItsEnd) finished(piece.utterance)
        }
    }

    private fun CoroutineScope.ask(answer: Answer, piece: Piece): Deferred<ByteArray?> = async { fetch(piece.text, answer.name) }

    private fun giveToThePhone(answer: Answer) {
        answer.isOnThePhone = true
        val (said, rest) = answer.pieces.withIndex().partition { it.index < answer.next }
        val begun = said.map { it.value.utterance }.toSet()
        val left = rest.groupBy({ it.value.utterance }, { it.value.text })
        answer.parts.forEach { (utterance, spoken) ->
            val words = left[utterance] ?: return@forEach
            sayOnThePhone(utterance, if (utterance in begun) spoken.copy(text = words.joinToString(" ")) else spoken)
        }
    }
}
