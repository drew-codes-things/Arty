package app.arty.ui

import android.content.ActivityNotFoundException
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material3.BottomSheetDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.UriHandler
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.core.ReplySteps
import app.arty.core.StepPage
import app.arty.core.StepRow
import app.arty.core.StepState
import app.arty.core.OpenSteps

private val TOUCH_HEIGHT = 48.dp
private val MARKER_WIDTH = 20.dp

@Composable
internal fun StepsLine(words: String, onClick: () -> Unit) {
    Row(
        Modifier.heightIn(min = TOUCH_HEIGHT).clip(MaterialTheme.shapes.small)
            .clickable(onClickLabel = "Show the steps", role = Role.Button, onClick = onClick)
            .padding(end = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(words, style = MaterialTheme.typography.labelLarge, color = ArtyColors.TextDim, modifier = Modifier.weight(1f, fill = false))
        Spacer(Modifier.width(4.dp))
        Icon(ArtyIcons.Chevron, contentDescription = null, tint = ArtyColors.TextFaint, modifier = Modifier.size(16.dp))
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun StepsSheetHost(vm: ArtyViewModel) {
    val open = vm.openSteps ?: return
    val timeline = vm.shownSteps ?: return
    StepsDialog(onClose = vm::closeStepsSheet) {
        StepsSummary(ReplySteps.rows(timeline, isRunning = open == OpenSteps.Running), onClose = vm::closeStepsSheet)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun StepsDialog(onClose: () -> Unit, content: @Composable () -> Unit) {
    ModalBottomSheet(
        onDismissRequest = onClose,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        dragHandle = { BottomSheetDefaults.DragHandle(color = ArtyColors.LineStrong) },
    ) {
        val keys = remember { FocusRequester() }
        Box(Modifier.focusRequester(keys).onKeyEvent { closesTheSheet(it.key, it.type).also { closes -> if (closes) onClose() } }.focusable()) {
            content()
        }
        LaunchedEffect(Unit) { keys.requestFocus() }
    }
}

internal fun closesTheSheet(key: Key, type: KeyEventType): Boolean = key == Key.Escape && type == KeyEventType.KeyUp

@Composable
internal fun StepsSummary(rows: List<StepRow>, onClose: () -> Unit) {
    var unfolded by rememberSaveable { mutableStateOf(listOf<String>()) }
    val browser = LocalUriHandler.current
    Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Summary", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f).semantics { heading() })
            ArtyIconButton(onClick = onClose) { Icon(Icons.Filled.Close, "Close", tint = ArtyColors.TextDim) }
        }
        LazyColumn(Modifier.fillMaxWidth().padding(top = 4.dp, bottom = 16.dp)) {
            items(rows, key = { it.key }) { row ->
                StepItem(
                    row, isLast = row.key == rows.last().key, isUnfolded = row.key in unfolded,
                    onFold = { unfolded = if (row.key in unfolded) unfolded - row.key else unfolded + row.key },
                    onOpen = { openPage(browser, it) },
                )
            }
        }
    }
}

private fun openPage(browser: UriHandler, url: String) {
    try {
        browser.openUri(url)
    } catch (error: ActivityNotFoundException) {
        return
    } catch (error: IllegalArgumentException) {
        return
    }
}

@Composable
private fun StepItem(row: StepRow, isLast: Boolean, isUnfolded: Boolean, onFold: () -> Unit, onOpen: (String) -> Unit) {
    Row(Modifier.fillMaxWidth().then(if (isLast) Modifier else Modifier.lineToTheNextStep())) {
        Box(Modifier.size(MARKER_WIDTH), contentAlignment = Alignment.Center) { Marker(row) }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f).padding(bottom = 16.dp)) {
            StepWords(row, isUnfolded, onFold)
            if (isUnfolded) row.pages.forEach { PageCard(it, onOpen) }
        }
    }
}

private fun Modifier.lineToTheNextStep(): Modifier = drawBehind {
    val centre = MARKER_WIDTH.toPx() / 2
    val x = if (layoutDirection == LayoutDirection.Ltr) centre else size.width - centre
    drawLine(ArtyColors.LineStrong, Offset(x, MARKER_WIDTH.toPx()), Offset(x, size.height), strokeWidth = 1.dp.toPx())
}

@Composable
private fun Marker(row: StepRow) {
    val failed = row.state == StepState.FAILED
    if (row.isSearch) {
        Icon(ArtyIcons.Globe, contentDescription = null, modifier = Modifier.size(18.dp),
            tint = if (failed) ArtyColors.SignalText else ArtyColors.TextDim)
        return
    }
    val colour = when (row.state) {
        StepState.FAILED, StepState.LIVE -> ArtyColors.Signal
        StepState.WAITING -> ArtyColors.Caution
        StepState.RUNNING, StepState.DONE -> ArtyColors.TextFaint
    }
    Box(Modifier.size(if (row.state == StepState.LIVE) 9.dp else 7.dp).clip(CircleShape).background(colour))
}

private fun spokenState(state: StepState): String? = when (state) {
    StepState.FAILED -> "Failed"
    StepState.WAITING -> "Waiting for you"
    StepState.RUNNING, StepState.LIVE -> "In progress"
    StepState.DONE -> null
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StepWords(row: StepRow, isUnfolded: Boolean, onFold: () -> Unit) {
    val folds = row.pages.isNotEmpty()
    val toggle = if (!folds) Modifier else Modifier.heightIn(min = TOUCH_HEIGHT).clip(MaterialTheme.shapes.small)
        .clickable(onClickLabel = if (isUnfolded) "Hide pages" else "Show pages", role = Role.Button, onClick = onFold)
    val spoken = listOfNotNull(spokenState(row.state), if (folds) (if (isUnfolded) "Expanded" else "Collapsed") else null)
    Row(
        toggle.fillMaxWidth().semantics(mergeDescendants = true) { if (spoken.isNotEmpty()) stateDescription = spoken.joinToString(", ") },
    ) {
        Column(Modifier.weight(1f)) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(row.label, style = MaterialTheme.typography.bodyMedium,
                    color = if (row.state == StepState.FAILED) ArtyColors.SignalText else ArtyColors.Text)
                if (row.note.isNotEmpty()) {
                    Text(row.note, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextFaint,
                        modifier = Modifier.align(Alignment.CenterVertically))
                }
            }
            if (row.detail.isNotEmpty()) Text(row.detail, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        }
        if (folds) {
            Icon(if (isUnfolded) Icons.Filled.KeyboardArrowDown else ArtyIcons.Chevron, contentDescription = null,
                tint = ArtyColors.TextFaint, modifier = Modifier.size(20.dp))
        }
    }
}

@Composable
private fun PageCard(page: StepPage, onOpen: (String) -> Unit) {
    val url = page.url
    val tap = if (url == null) Modifier else Modifier.clickable(onClickLabel = "Open page", role = Role.Button) { onOpen(url) }
    Column(
        Modifier.fillMaxWidth().padding(top = 4.dp).clip(MaterialTheme.shapes.small).background(ArtyColors.FillHover)
            .then(tap).heightIn(min = TOUCH_HEIGHT).padding(horizontal = 12.dp, vertical = 6.dp)
            .semantics(mergeDescendants = true) {},
        verticalArrangement = Arrangement.Center,
    ) {
        Text(page.title, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Text)
        if (page.site.isNotEmpty() && page.site != page.title) {
            Text(page.site, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
        }
    }
}
