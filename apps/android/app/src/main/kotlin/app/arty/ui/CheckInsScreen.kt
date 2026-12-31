package app.arty.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import app.arty.ArtyViewModel
import app.arty.core.CheckIn
import app.arty.core.CheckInWaiting
import app.arty.core.CheckIns
import app.arty.core.HiddenText

@Composable
fun CheckInsScreen(vm: ArtyViewModel) {
    var deleting by remember { mutableStateOf<CheckIn?>(null) }
    LaunchedEffect(vm.updates) { vm.refreshCheckIns() }
    LifecycleResumeEffect(Unit) {
        vm.refreshRingNote()
        onPauseOrDispose { }
    }
    val checkIns = vm.checkIns
    Column(Modifier.fillMaxSize()) {
        ScreenHeader(CheckIns.TITLE, vm.loading, vm::refreshCheckIns)
        LazyColumn(contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item(key = "help") { Notice(CheckIns.HELP) }
            item(key = "ring") { RingSwitch(vm) }
            vm.checkInProblem?.let { item(key = "problem") { Notice(it, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) } }
            if (checkIns != null && checkIns.isEmpty()) item(key = "empty") { Notice(CheckIns.EMPTY) }
            items(checkIns.orEmpty(), key = { it.id }) { checkIn -> CheckInCard(checkIn, vm, onDelete = { deleting = checkIn }) }
        }
    }
    deleting?.let { checkIn ->
        ArtyDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Delete this check-in?") },
            text = { Text("${checkIn.whenText}\n${CheckIns.aboutLine(checkIn)}") },
            confirmButton = { ArtyTextButton("Delete", onClick = { vm.deleteCheckIn(checkIn); deleting = null }) },
            dismissButton = { ArtyTextButton("Keep", onClick = { deleting = null }, colour = ArtyColors.TextDim) },
        )
    }
}

@Composable
private fun RingSwitch(vm: ArtyViewModel) {
    Card(ArtyColors.TextDim) {
        SwitchRow(CheckIns.RING_SWITCH, vm.ringAllowed, vm::allowRing)
        Text(CheckIns.RING_HELP, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        vm.ringNote?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution, modifier = Modifier.padding(top = 4.dp)) }
    }
}

@Composable
internal fun SwitchRow(label: String, isOn: Boolean, onChange: (Boolean) -> Unit, enabled: Boolean = true) {
    Row(
        Modifier.fillMaxWidth().toggleable(value = isOn, enabled = enabled, role = Role.Switch, onValueChange = onChange).padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f).padding(end = 12.dp))
        Switch(checked = isOn, onCheckedChange = null, enabled = enabled)
    }
}

@Composable
private fun CheckInCard(checkIn: CheckIn, vm: ArtyViewModel, onDelete: () -> Unit) {
    Card(if (checkIn.waiting != null) ArtyColors.Caution else if (checkIn.isPaused) ArtyColors.TextFaint else ArtyColors.TextDim) {
        SwitchRow(checkIn.whenText.replaceFirstChar(Char::titlecase), !checkIn.isPaused, { vm.stepCheckIn(checkIn.id, if (it) CheckIns.RESUME else CheckIns.PAUSE) })
        Text(CheckIns.aboutLine(checkIn), style = MaterialTheme.typography.bodyMedium)
        Text(CheckIns.wayLine(checkIn), style = MaterialTheme.typography.bodyMedium)
        if (checkIn.isOnceAWeek) Text(CheckIns.ONCE_A_WEEK, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution)
        checkIn.next?.let { Text("Next: ${time(it)}", style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextDim) }
        checkIn.waiting?.let { WaitingButtons(it, vm) }
        ArtyTextButton("Delete", onClick = onDelete, colour = ArtyColors.TextDim)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WaitingButtons(waiting: CheckInWaiting, vm: ArtyViewModel) {
    Text(HiddenText.marked(waiting.title), style = MaterialTheme.typography.titleSmall, color = ArtyColors.Caution, modifier = Modifier.padding(top = 8.dp))
    HiddenNote(waiting.title)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        ArtyButton(onClick = { vm.startCheckIn(waiting.id, waiting.due, byCall = false) }) { Text("Start") }
        ArtyQuietButton(onClick = { vm.stepCheckIn(waiting.id, CheckIns.SKIP, waiting.due) }) { Text("Skip") }
        if (waiting.asksToGoOn) ArtyOutlinedButton(onClick = { vm.stepCheckIn(waiting.id, CheckIns.GO_ON) }) { Text("Go on") }
    }
}
