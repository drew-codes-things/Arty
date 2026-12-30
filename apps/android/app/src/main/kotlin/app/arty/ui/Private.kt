package app.arty.ui

import android.app.Activity
import android.view.Window
import android.view.WindowManager
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.pointer.AwaitPointerEventScope
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import java.util.WeakHashMap

internal class PrivatePages<W : Any>(private val protect: (W) -> Unit, private val open: (W) -> Unit) {
    private val shownOn = WeakHashMap<W, Int>()

    fun show(window: W) {
        shownOn[window] = (shownOn[window] ?: 0) + 1
        protect(window)
    }

    fun leave(window: W) {
        val left = (shownOn.remove(window) ?: return) - 1
        if (left > 0) shownOn[window] = left else open(window)
    }
}

private val privatePages = PrivatePages<Window>(
    { it.addFlags(WindowManager.LayoutParams.FLAG_SECURE) }, { it.clearFlags(WindowManager.LayoutParams.FLAG_SECURE) },
)

@Composable
internal fun HiddenFromScreenshots() {
    val window = (LocalContext.current as? Activity)?.window
    DisposableEffect(window) {
        window?.let(privatePages::show)
        onDispose { window?.let(privatePages::leave) }
    }
}

internal fun Modifier.onEveryTouch(onTouch: () -> Unit): Modifier = this
    .onPreviewKeyEvent {
        onTouch()
        false
    }
    .pointerInput(onTouch) {
        awaitPointerEventScope { tellEveryTouch(onTouch) }
    }

internal suspend fun AwaitPointerEventScope.tellEveryTouch(onTouch: () -> Unit) {
    while (true) {
        awaitPointerEvent(PointerEventPass.Initial)
        onTouch()
    }
}
