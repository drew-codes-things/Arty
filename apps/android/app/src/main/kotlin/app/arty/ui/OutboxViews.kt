package app.arty.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DatePicker
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TimePicker
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import kotlinx.coroutines.delay
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.core.Delivery
import app.arty.core.Outbox
import app.arty.core.Snooze
import app.arty.core.SnoozeChoice
import app.arty.data.StoredMessage
import java.time.ZoneId

@Composable
fun DeliveryNote(message: StoredMessage, vm: ArtyViewModel) {
    val label = Outbox.label(message.delivery)
    if (label.isEmpty()) return
    val waiting = message.delivery == Delivery.WAITING
    Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.End) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End, verticalAlignment = Alignment.CenterVertically) {
            Text(label, style = MaterialTheme.typography.labelSmall, color = if (waiting) ArtyColors.TextFaint else ArtyColors.SignalText)
            ArtyTextButton(if (waiting) "Send now" else "Retry", onClick = vm::retryHeld, enabled = vm.thinkingSince == null)
            ArtyTextButton("Delete", onClick = vm::deleteHeld, colour = ArtyColors.TextDim)
        }
        if (!waiting) Text(Outbox.RETRY_NOTE, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
    }
}

@Composable
fun SnoozeNote(vm: ArtyViewModel) {
    var nowMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val until = vm.current.snoozedUntil
    LaunchedEffect(until) {
        nowMs = System.currentTimeMillis()
        if (until != null && until > nowMs) {
            delay(until - nowMs)
            nowMs = System.currentTimeMillis()
        }
    }
    val note = vm.snoozeNote(nowMs) ?: return
    Row(
        Modifier.fillMaxWidth().background(ArtyColors.Surface).padding(start = 16.dp, end = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(note, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextDim, modifier = Modifier.weight(1f))
        ArtyTextButton("Clear snooze", onClick = vm::clearSnooze)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SnoozeDialog(vm: ArtyViewModel, onDismiss: () -> Unit) {
    var picking by remember { mutableStateOf(false) }
    if (!picking) {
        AlertDialog(
            onDismissRequest = onDismiss,
            title = { Text("Snooze this chat") },
            text = {
                Column {
                    Text("No notifications from it until then.", style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
                    SnoozeChoice.entries.forEach { choice ->
                        ArtyTextButton(choice.label, onClick = {
                            if (choice == SnoozeChoice.CUSTOM) picking = true else { vm.snooze(choice); onDismiss() }
                        })
                    }
                }
            },
            confirmButton = {},
            dismissButton = { ArtyTextButton("Cancel", onClick = onDismiss, colour = ArtyColors.TextDim) },
        )
        return
    }
    val dateState = rememberDatePickerState()
    val timeState = rememberTimePickerState(initialHour = 8, initialMinute = 0, is24Hour = true)
    AlertDialog(
        onDismissRequest = onDismiss,
        text = {
            Column(Modifier.fillMaxWidth()) {
                DatePicker(state = dateState, title = null, headline = null, showModeToggle = false)
                TimePicker(state = timeState)
            }
        },
        confirmButton = {
            ArtyTextButton("Snooze", onClick = {
                val day = dateState.selectedDateMillis
                vm.snooze(SnoozeChoice.CUSTOM, day?.let { Snooze.customMillis(it, timeState.hour, timeState.minute, ZoneId.systemDefault()) })
                onDismiss()
            })
        },
        dismissButton = { ArtyTextButton("Cancel", onClick = onDismiss, colour = ArtyColors.TextDim) },
    )
}
