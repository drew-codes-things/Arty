package app.arty.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AlertDialogDefaults
import androidx.compose.material3.BottomSheetDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import app.arty.ArtyViewModel

private const val SCRIM_ALPHA = 0.6f
private val CardWidth = 280.dp..560.dp
private val SheetWidth = 640.dp
private val RoomToCloseASheet = 48.dp

@Stable
private class InPageWindows {
    val open = mutableStateListOf<@Composable BoxScope.() -> Unit>()
}

private val LocalInPageWindows = staticCompositionLocalOf { InPageWindows() }
private val LocalIsSignRoomTaken = compositionLocalOf { false }
val LocalIsCameraOn = compositionLocalOf { false }

@Composable
fun UnderTheSign(vm: ArtyViewModel, content: @Composable () -> Unit) {
    val windows = remember { InPageWindows() }
    CompositionLocalProvider(
        LocalInPageWindows provides windows,
        LocalIsSignRoomTaken provides vm.isSignRoomTaken,
        LocalIsCameraOn provides (vm.liveState.sign != null),
        content = content,
    )
}

internal fun topTakenBySign(isTaken: Boolean, all: WindowInsets): WindowInsets = if (isTaken) all.only(WindowInsetsSides.Top) else WindowInsets(0)

@Composable
fun InPageWindowsHost() = Box(Modifier.fillMaxSize()) {
    LocalInPageWindows.current.open.forEach { window -> key(window) { window() } }
}

@Composable
fun Modifier.quietUnderAWindow(): Modifier =
    if (LocalInPageWindows.current.open.isEmpty()) this else clearAndSetSemantics {}

@Composable
private fun staysUnderTheSign(): Boolean {
    var stays by remember { mutableStateOf(false) }
    if (LocalIsSignRoomTaken.current && !stays) stays = true
    return stays
}

@Composable
private fun InPageWindow(onDismiss: () -> Unit, content: @Composable BoxScope.() -> Unit) {
    val windows = LocalInPageWindows.current
    val dismiss by rememberUpdatedState(onDismiss)
    val shown by rememberUpdatedState(content)
    DisposableEffect(windows) {
        val window: @Composable BoxScope.() -> Unit = {
            val focus = LocalFocusManager.current
            LaunchedEffect(Unit) { focus.clearFocus() }
            BackHandler { dismiss() }
            val press = remember { MutableInteractionSource() }
            Box(
                Modifier.matchParentSize().background(ArtyColors.Shadow.copy(alpha = SCRIM_ALPHA))
                    .clickable(interactionSource = press, indication = null, onClickLabel = "Close") { dismiss() },
            )
            Box(Modifier.matchParentSize().windowInsetsPadding(WindowInsets.safeDrawing).semantics { paneTitle = "Arty" }) { shown() }
        }
        windows.open += window
        onDispose { windows.open -= window }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ArtyDialog(
    onDismissRequest: () -> Unit,
    confirmButton: @Composable () -> Unit,
    dismissButton: @Composable () -> Unit,
    title: (@Composable () -> Unit)? = null,
    text: (@Composable () -> Unit)? = null,
    scroll: ScrollState = rememberScrollState(),
) {
    if (!staysUnderTheSign()) {
        val scrolled: (@Composable () -> Unit)? = text?.let { { Column(Modifier.verticalScroll(scroll)) { it() } } }
        return AlertDialog(onDismissRequest, confirmButton, dismissButton = dismissButton, title = title, text = scrolled)
    }
    InPageWindow(onDismissRequest) {
        Surface(
            Modifier.align(Alignment.Center).padding(12.dp).widthIn(CardWidth.start, CardWidth.endInclusive),
            shape = AlertDialogDefaults.shape, color = AlertDialogDefaults.containerColor, contentColor = AlertDialogDefaults.textContentColor,
        ) {
            Column(Modifier.verticalScroll(scroll).padding(24.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                title?.let { ProvideTextStyle(MaterialTheme.typography.headlineSmall.copy(color = AlertDialogDefaults.titleContentColor), it) }
                text?.let { ProvideTextStyle(MaterialTheme.typography.bodyMedium, it) }
                FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)) {
                    dismissButton()
                    confirmButton()
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ArtySheet(onDismissRequest: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    if (!staysUnderTheSign()) return ModalBottomSheet(
        onDismissRequest = onDismissRequest,
        dragHandle = { BottomSheetDefaults.DragHandle(color = ArtyColors.LineStrong) },
        content = content,
    )
    InPageSheet(onDismissRequest, content)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun InPageSheet(onDismiss: () -> Unit, content: @Composable ColumnScope.() -> Unit) = InPageWindow(onDismiss) {
    Surface(
        Modifier.align(Alignment.BottomCenter).padding(top = RoomToCloseASheet).widthIn(max = SheetWidth).fillMaxWidth(),
        shape = BottomSheetDefaults.ExpandedShape, color = BottomSheetDefaults.ContainerColor,
    ) { Column(Modifier.padding(top = 16.dp), content = content) }
}

@Composable
fun ArtyMenu(expanded: Boolean, onDismissRequest: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    if (!(expanded && staysUnderTheSign())) return DropdownMenu(expanded = expanded, onDismissRequest = onDismissRequest, shape = MaterialTheme.shapes.medium, content = content)
    InPageSheet(onDismissRequest) { Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp), content = content) }
}

@Composable
fun ArtyFullScreen(onDismissRequest: () -> Unit, content: @Composable () -> Unit) {
    if (!staysUnderTheSign()) return Dialog(onDismissRequest = onDismissRequest, properties = DialogProperties(usePlatformDefaultWidth = false), content = content)
    InPageWindow(onDismissRequest) { content() }
}
