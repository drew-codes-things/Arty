package app.arty.ui

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.layout.boundsInWindow
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInWindow
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.dp

private const val TOLERANCE_PX = 1f
private const val FRAMES_UNTIL_LAID_OUT = 2
private const val MORE_TO_READ = "There is more to read. Scroll to see all of it."

internal data class LineEdges(val top: Float, val bottom: Float)

@Stable
internal class FloatingCover {
    var top by mutableStateOf(Float.POSITIVE_INFINITY)
}

internal fun Modifier.covering(cover: FloatingCover): Modifier = composed {
    DisposableEffect(cover) { onDispose { cover.top = Float.POSITIVE_INFINITY } }
    onGloballyPositioned { cover.top = it.positionInWindow().y }
}

@Stable
internal class SeenLines(private val cover: FloatingCover = FloatingCover(), private val isAtRest: () -> Boolean) {
    var drawnAt by mutableStateOf<LineEdges?>(null)
    var topInWindow by mutableStateOf(0f)
    var isAllSeen by mutableStateOf(false)
        private set
    private var lines: List<LineEdges> = emptyList()
    private val seen = mutableSetOf<Int>()

    fun laidOut(now: List<LineEdges>) {
        if (now == lines) return
        lines = now
        seen.clear()
    }

    fun inSight(top: Float, bottom: Float) {
        if (!isAtRest()) return
        val end = minOf(bottom, cover.top - topInWindow)
        lines.forEachIndexed { index, line -> if (line.top >= top - TOLERANCE_PX && line.bottom <= end + TOLERANCE_PX) seen += index }
        if (lines.isNotEmpty() && seen.size == lines.size) isAllSeen = true
    }
}

internal fun SeenLines.laidOut(text: TextLayoutResult) = laidOut(List(text.lineCount) { LineEdges(text.getLineTop(it), text.getLineBottom(it)) })

internal fun Modifier.watchedBy(lines: SeenLines): Modifier = onGloballyPositioned { text ->
    val shown = text.boundsInWindow()
    val top = text.positionInWindow().y
    lines.topInWindow = top
    lines.drawnAt = LineEdges(shown.top - top, shown.bottom - top).takeIf { shown.width > 0f && shown.height > 0f }
}.drawBehind { lines.drawnAt?.let { lines.inSight(it.top, it.bottom) } }

internal fun isEndInSight(shownBottom: Float, end: Float): Boolean = shownBottom >= end - TOLERANCE_PX

internal fun Modifier.endWatched(onSeen: (Boolean) -> Unit): Modifier = composed {
    val tell by rememberUpdatedState(onSeen)
    DisposableEffect(Unit) { onDispose { tell(false) } }
    onGloballyPositioned { text ->
        val shown = text.boundsInWindow()
        tell(shown.height > 0f && isEndInSight(shown.bottom, text.positionInWindow().y + text.size.height))
    }
}

@Stable
internal class PromptInSight(hasPreview: Boolean, cover: FloatingCover = FloatingCover(), isAtRest: () -> Boolean) {
    val heading = SeenLines(cover, isAtRest)
    val preview = SeenLines(cover, isAtRest)
    val box = ScrollState(0)
    val hasMore by derivedStateOf { !heading.isAllSeen || (hasPreview && (!preview.isAllSeen || box.canScrollForward)) }
}

@Composable
internal fun MoreToRead(hasMore: Boolean) {
    var keepsRoom by remember { mutableStateOf(false) }
    LaunchedEffect(hasMore) {
        if (!hasMore) return@LaunchedEffect
        repeat(FRAMES_UNTIL_LAID_OUT) { withFrameNanos {} }
        keepsRoom = true
    }
    if (!hasMore && !keepsRoom) return
    val look = if (hasMore) Modifier else Modifier.alpha(0f).clearAndSetSemantics {}
    Text(MORE_TO_READ, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution, modifier = look.padding(top = 4.dp))
}
