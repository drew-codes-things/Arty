package app.arty.ui

import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.interaction.collectIsDraggedAsState
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos

private const val PLACE_SEPARATOR = "/"
private const val HALF = 2
private const val END_NUDGE_PX = 100_000f

@Stable
internal class Following {
    var isOn by mutableStateOf(true)
        private set
    private var openBefore: Set<String>? = null
    private var open: Set<String> = emptySet()

    fun pause() {
        isOn = false
        openBefore = null
    }

    fun resume() {
        isOn = true
        openBefore = null
    }

    fun dragged(isDragged: Boolean, isAtTheEnd: Boolean) {
        if (isDragged) pause() else if (isAtTheEnd) resume()
    }

    fun unfolded(keys: Set<String>, isAtTheEnd: Boolean) {
        val before = open
        open = inSight(keys)
        val hasOpened = !before.containsAll(open)
        val isBackAsItWas = openBefore?.containsAll(open) == true
        when {
            hasOpened && isOn -> {
                pause()
                openBefore = before
            }
            !hasOpened && open != before && (isAtTheEnd || isBackAsItWas) -> resume()
        }
    }

    fun goesAlong(isAtTheEnd: Boolean, hasNewQuestion: Boolean): Boolean {
        if (isAtTheEnd && hasNewQuestion) resume()
        return isAtTheEnd && isOn
    }

    private fun inSight(keys: Set<String>): Set<String> = keys.filter { key ->
        val parts = key.split(PLACE_SEPARATOR)
        parts.size == 1 || (parts.first() in keys && (parts.size == 2 || parts.take(2).joinToString(PLACE_SEPARATOR) in keys))
    }.toSet()
}

internal data class Stretch(val top: Int, val height: Int)

internal fun isInSight(shown: Stretch?, viewTop: Int, viewEnd: Int): Boolean {
    if (shown == null) return false
    val seen = minOf(shown.top + shown.height, viewEnd) - maxOf(shown.top, viewTop)
    return seen * HALF >= minOf(shown.height, viewEnd - viewTop)
}

internal suspend fun LazyListState.goToTheEnd(items: Int) {
    scrollToItem(items - 1)
    scrollBy(END_NUDGE_PX)
}

@Composable
internal fun rememberFollowing(owner: String, list: LazyListState, unfolded: Unfolded): Following {
    val following = remember(owner) { Following() }
    val isDragged by list.interactionSource.collectIsDraggedAsState()
    val isMoving = list.isScrollInProgress
    LaunchedEffect(isDragged, isMoving) { if (isDragged || !isMoving) following.dragged(isDragged, isAtTheEnd = !list.canScrollForward) }
    LaunchedEffect(unfolded.keys) {
        withFrameNanos {}
        following.unfolded(unfolded.keys, isAtTheEnd = !list.canScrollForward)
    }
    return following
}
