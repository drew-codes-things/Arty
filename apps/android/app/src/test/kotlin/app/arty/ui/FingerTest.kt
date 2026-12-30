package app.arty.ui

import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.input.pointer.AwaitPointerEventScope
import androidx.compose.ui.input.pointer.PointerEvent
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerId
import androidx.compose.ui.input.pointer.PointerInputChange
import androidx.compose.ui.platform.ViewConfiguration
import androidx.compose.ui.unit.IntSize
import app.arty.core.PcEvent
import kotlinx.coroutines.CancellationException
import kotlin.coroutines.Continuation
import kotlin.coroutines.EmptyCoroutineContext
import kotlin.coroutines.startCoroutine
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class FingerTest {
    private class Touches(private vararg val changes: PointerInputChange) : AwaitPointerEventScope {
        private var next = 0
        val passes = mutableListOf<PointerEventPass>()
        override val size = IntSize(100, 100)
        override val extendedTouchPadding = Size.Zero
        override val density = 1f
        override val fontScale = 1f
        override val viewConfiguration: ViewConfiguration get() = error("not asked for")
        override val currentEvent get() = PointerEvent(listOf(changes[next - 1]))

        override suspend fun awaitPointerEvent(pass: PointerEventPass): PointerEvent {
            passes += pass
            if (next == changes.size) throw CancellationException("the page went away")
            return PointerEvent(listOf(changes[next++]))
        }
    }

    private fun Touches.play(gesture: suspend AwaitPointerEventScope.() -> Unit) {
        var outcome: Result<Unit>? = null
        gesture.startCoroutine(this, Continuation(EmptyCoroutineContext) { outcome = it })
        checkNotNull(outcome).getOrThrow()
    }

    private fun touch(place: Offset, isDown: Boolean, wasDown: Boolean) =
        PointerInputChange(PointerId(1), 0, place, isDown, 0, place, wasDown, isInitiallyConsumed = false)

    private val down = touch(Offset(20f, 20f), isDown = true, wasDown = false)
    private val up = touch(Offset(40f, 40f), isDown = false, wasDown = true)

    @Test
    fun `a finger that goes up is sent, at the place where it went up`() {
        val sent = mutableListOf<PcEvent>()
        Touches(down, up).play { followFinger(IntSize(100, 100), "left", sent::add) {} }
        assertEquals(listOf("down", PcEvent.UP), sent.map { it.type })
        assertEquals(PcEvent.press(PcEvent.UP, "left", PcEvent.share(40f, 100), PcEvent.share(40f, 100)), sent.last())
    }

    @Test
    fun `a finger that is still down when the page goes is let go`() {
        val sent = mutableListOf<PcEvent>()
        assertFailsWith<CancellationException> { Touches(down).play { followFinger(IntSize(100, 100), "right", sent::add) {} } }
        assertEquals(listOf("down", PcEvent.UP), sent.map { it.type })
        assertEquals("right", sent.last().fields["button"])
    }

    @Test
    fun `every touch is told, before a field on the page takes it`() {
        var told = 0
        val touches = Touches(down, up)
        assertFailsWith<CancellationException> { touches.play { tellEveryTouch { told++ } } }
        assertEquals(2, told)
        assertEquals(setOf(PointerEventPass.Initial), touches.passes.toSet())
    }
}
