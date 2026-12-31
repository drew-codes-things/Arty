package app.arty.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.core.HiddenText
import app.arty.core.UndoEntry
import app.arty.core.UndoPage
import kotlinx.coroutines.delay

@Composable
fun UndoScreen(vm: ArtyViewModel) {
    var asking by remember { mutableStateOf<UndoEntry?>(null) }
    val list = vm.undoList
    LaunchedEffect(Unit) { vm.refreshUndo() }
    val keepRefreshing = vm.foreground && list != null && UndoPage.isCounting(list.items)
    LaunchedEffect(keepRefreshing) {
        while (keepRefreshing) {
            delay(UndoPage.COUNTING_REFRESH_MS)
            vm.reloadUndo()
        }
    }
    Column(Modifier.fillMaxSize()) {
        ScreenHeader(UndoPage.TITLE, vm.loading, vm::refreshUndo)
        LazyColumn(contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item(key = "help") { Notice(UndoPage.HELP) }
            vm.undoStatus?.let { item(key = "status") { Notice(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) } }
            if (list != null && list.items.isEmpty()) item(key = "empty") { Notice(UndoPage.EMPTY) }
            items(list?.items.orEmpty(), key = { it.id }) { entry -> UndoCard(entry, list?.windowMinutes ?: 0, onUndo = { asking = entry }) }
            item(key = "ask-in-chat") { Notice(UndoPage.ASK_IN_CHAT) }
        }
    }
    asking?.let { entry ->
        ArtyDialog(
            onDismissRequest = { asking = null },
            title = { Text(UndoPage.QUESTION) },
            text = {
                Column {
                    Text(HiddenText.marked(entry.what))
                    HiddenNote(entry.what)
                }
            },
            confirmButton = { ArtyTextButton("Undo", onClick = { vm.undoEntry(entry); asking = null }) },
            dismissButton = { ArtyTextButton("Keep", onClick = { asking = null }, colour = ArtyColors.TextDim) },
        )
    }
}

@Composable
private fun UndoCard(entry: UndoEntry, windowMinutes: Int, onUndo: () -> Unit) {
    Card(if (entry.secondsLeft != null) ArtyColors.Caution else ArtyColors.TextDim) {
        Text(UndoPage.state(entry), style = KickerStyle, color = ArtyColors.TextDim)
        Text(HiddenText.marked(entry.what), style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(top = 4.dp))
        HiddenNote(entry.what)
        Text(time(entry.created), style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextDim)
        UndoPage.until(entry, windowMinutes)?.let {
            Text("Can be undone until ${time(it)}", style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextDim)
        }
        if (entry.canUndo) {
            ArtyQuietButton(onClick = onUndo, modifier = Modifier.padding(top = 6.dp).semantics { contentDescription = "Undo: ${HiddenText.marked(entry.what)}" }) { Text("Undo") }
        }
    }
}

@Composable
internal fun Notice(text: String, modifier: Modifier = Modifier) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim, modifier = modifier.padding(horizontal = 4.dp))
}
