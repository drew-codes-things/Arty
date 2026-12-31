package app.arty.ui

import android.graphics.Bitmap
import android.os.SystemClock
import androidx.compose.foundation.Image
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isAltPressed
import androidx.compose.ui.input.key.isCtrlPressed
import androidx.compose.ui.input.key.isMetaPressed
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.key.utf16CodePoint
import androidx.compose.ui.input.pointer.AwaitPointerEventScope
import androidx.compose.ui.input.pointer.PointerEvent
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleStartEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import app.arty.OwnPcViewModel
import app.arty.core.OwnPc
import app.arty.core.PcButton
import app.arty.core.PcEvent
import app.arty.core.PcKeys
import kotlinx.coroutines.delay
import kotlin.math.abs
import kotlin.math.roundToInt

private class SpecialKey(val label: String, val spoken: String, vararg val names: String)

private val SPECIAL_KEYS = listOf(
    SpecialKey("Enter", "Enter", "enter"), SpecialKey("Tab", "Tab", "tab"), SpecialKey("Esc", "Escape", "escape"),
    SpecialKey("\u232b", "Backspace", "backspace"), SpecialKey("\u2190", "Left", "left"), SpecialKey("\u2191", "Up", "up"),
    SpecialKey("\u2193", "Down", "down"), SpecialKey("\u2192", "Right", "right"), SpecialKey("Ctrl+A", "Control A", "ctrl", "a"),
    SpecialKey("Ctrl+C", "Control C", "ctrl", "c"), SpecialKey("Ctrl+V", "Control V", "ctrl", "v"), SpecialKey("Ctrl+W", "Control W", "ctrl", "w"),
)
private val KEYBOARD_NAMES = mapOf(
    Key.Enter to "enter", Key.NumPadEnter to "enter", Key.Tab to "tab", Key.Escape to "escape", Key.Backspace to "backspace", Key.Delete to "delete",
    Key.MoveHome to "home", Key.MoveEnd to "end", Key.PageUp to "page_up", Key.PageDown to "page_down", Key.DirectionUp to "up",
    Key.DirectionDown to "down", Key.DirectionLeft to "left", Key.DirectionRight to "right",
)
private const val LEFT = "left"
private const val RIGHT = "right"
private const val CONFIRM_MS = 4_000L

@Composable
fun OwnPcScreen(onNotice: (String) -> Unit) {
    val pc: OwnPcViewModel = viewModel()
    var isRightClick by remember { mutableStateOf(false) }
    HiddenFromScreenshots()
    LifecycleStartEffect(Unit) {
        pc.show()
        onStopOrDispose { pc.leave() }
    }
    LaunchedEffect(pc.said) {
        pc.said?.let(onNotice)
        pc.saidAloud()
    }
    Column(Modifier.fillMaxSize().imePadding()) {
        ScreenHeader(OwnPc.TITLE, pc.isBusy, pc::refresh)
        Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Notice(OwnPc.EXPLAINED)
            val status = pc.problem ?: pc.view?.let(OwnPc::statusLine).orEmpty()
            if (status.isNotEmpty()) Notice(status, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            PcButtons(pc)
            pc.picture?.let { PcPictureView(it, pc.hasIt, isRightClick, pc::act) }
            if (pc.hasIt) Hands(isRightClick, { isRightClick = it }, pc::act)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PcButtons(pc: OwnPcViewModel) {
    val buttons = OwnPc.buttons(pc.view, pc.isWatching)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (PcButton.Watch in buttons) ArtyButton(onClick = pc::startWatching, enabled = !pc.isBusy) { Text("Watch") }
        if (PcButton.TakeOver in buttons) TwoStepButton("Take over", "Tap again to take over", !pc.isBusy, pc::takeOver)
        if (PcButton.HandBack in buttons) ArtyButton(onClick = pc::handBack, enabled = !pc.isBusy) { Text("Hand back") }
    }
}

@Composable
internal fun TwoStepButton(label: String, confirmLabel: String, enabled: Boolean, onConfirm: () -> Unit, isQuiet: Boolean = false) {
    var isArmed by remember { mutableStateOf(false) }
    LaunchedEffect(isArmed) {
        if (!isArmed) return@LaunchedEffect
        delay(CONFIRM_MS)
        isArmed = false
    }
    val words = if (isArmed) confirmLabel else label
    val spoken = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
    val onClick = {
        if (isArmed) onConfirm()
        isArmed = !isArmed
    }
    if (isQuiet) ArtyTextButton(words, onClick, spoken, ArtyColors.TextDim, enabled)
    else ArtyButton(onClick, spoken, enabled) { Text(words) }
}

@Composable
private fun PcPictureView(picture: Bitmap, hasIt: Boolean, isRightClick: Boolean, onAct: (PcEvent) -> Unit) {
    val act by rememberUpdatedState(onAct)
    val button by rememberUpdatedState(if (isRightClick) RIGHT else LEFT)
    val focus = remember { FocusRequester() }
    val hands = if (!hasIt) Modifier else Modifier.focusRequester(focus).focusable().onKeyEvent { sendKey(it, act) }
        .pointerInput(Unit) { awaitEachGesture { followFinger(size, button, act, onDown = focus::requestFocus) } }
        .pointerInput(Unit) { awaitPointerEventScope { while (true) scrollWheel(awaitPointerEvent(), size, act) } }
    Image(
        picture.asImageBitmap(), contentDescription = "Arty's screen",
        modifier = Modifier.fillMaxWidth().aspectRatio(picture.width.toFloat() / picture.height).then(hands),
    )
}

internal suspend fun AwaitPointerEventScope.followFinger(
    size: IntSize, tapButton: String, act: (PcEvent) -> Unit, onDown: () -> Unit,
) {
    val down = awaitFirstDown()
    down.consume()
    onDown()
    val button = if (currentEvent.buttons.isSecondaryPressed) RIGHT else tapButton
    var place = down.position
    var movedAtMs = 0L
    act(pressAt("down", button, place, size))
    try {
        while (true) {
            val change = awaitPointerEvent().changes.firstOrNull { it.id == down.id } ?: break
            change.consume()
            place = change.position
            if (!change.pressed) break
            if (SystemClock.uptimeMillis() - movedAtMs < OwnPc.MOVE_GAP_MS) continue
            movedAtMs = SystemClock.uptimeMillis()
            act(PcEvent.move(PcEvent.share(place.x, size.width), PcEvent.share(place.y, size.height)))
        }
    } finally {
        act(pressAt(PcEvent.UP, button, place, size))
    }
}

private fun pressAt(way: String, button: String, place: Offset, size: IntSize): PcEvent =
    PcEvent.press(way, button, PcEvent.share(place.x, size.width), PcEvent.share(place.y, size.height))

private fun scrollWheel(event: PointerEvent, size: IntSize, act: (PcEvent) -> Unit) {
    val change = event.changes.firstOrNull()?.takeIf { event.type == PointerEventType.Scroll && it.scrollDelta.y != 0f } ?: return
    change.consume()
    val amount = abs(change.scrollDelta.y).roundToInt().coerceIn(1, OwnPc.MOST_SCROLL)
    val direction = if (change.scrollDelta.y > 0) "down" else "up"
    act(PcEvent.scroll(direction, amount, PcEvent.share(change.position.x, size.width), PcEvent.share(change.position.y, size.height)))
}

private fun sendKey(event: KeyEvent, act: (PcEvent) -> Unit): Boolean {
    if (event.type != KeyEventType.KeyDown) return false
    val character = event.utf16CodePoint.takeIf { it >= ' '.code }?.toChar()
        ?: event.nativeKeyEvent.getUnicodeChar(0).takeIf { it >= ' '.code }?.toChar()
    val step = PcKeys.event(KEYBOARD_NAMES[event.key], character, event.isCtrlPressed || event.isMetaPressed, event.isAltPressed, event.isShiftPressed)
    step?.let(act)
    return step != null
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Hands(isRightClick: Boolean, onRightClick: (Boolean) -> Unit, onAct: (PcEvent) -> Unit) {
    var typed by remember { mutableStateOf("") }
    LifecycleStartEffect(Unit) {
        onStopOrDispose { typed = "" }
    }
    Notice(OwnPc.WHAT_ARTY_SEES)
    SwitchRow("Tap is a right click", isRightClick, onRightClick)
    OutlinedTextField(
        value = typed, onValueChange = { typed = it.take(OwnPc.MOST_TEXT) },
        label = { Text("Text to type there") }, minLines = 2,
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.None, autoCorrectEnabled = false, keyboardType = KeyboardType.Password),
        shape = MaterialTheme.shapes.small, colors = artyFieldColors(),
        modifier = Modifier.fillMaxWidth(),
    )
    ArtyQuietButton(onClick = { onAct(PcEvent.text(typed)); typed = "" }, enabled = typed.isNotEmpty()) { Text("Type it") }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        SPECIAL_KEYS.forEach { key ->
            ArtyQuietButton(onClick = { onAct(PcEvent.keys(*key.names)) }, modifier = Modifier.semantics { contentDescription = key.spoken }) { Text(key.label) }
        }
    }
}
