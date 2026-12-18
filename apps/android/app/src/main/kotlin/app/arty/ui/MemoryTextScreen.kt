package app.arty.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import app.arty.ArtyViewModel
import app.arty.core.MemoryText
import app.arty.core.MemoryTextDoc
import app.arty.core.MemoryVersion
import java.text.DateFormat
import java.util.Date

private const val MEMORY_TEXT_HELP = "One \"## Name\" line for each name, then one \"- fact\" line for each fact about it. A fact can end in [where it came from, the day, how sure Arty is]: change its last word to sure, fairly sure or unsure. Save keeps the old version in History."
private const val MILLIS_PER_SECOND = 1000
private val MONOSPACE = TextStyle(fontFamily = FontFamily.Monospace)

@Composable
fun MemoryTextScreen(vm: ArtyViewModel, opened: MemoryTextDoc) {
    var text by remember(opened) { mutableStateOf(opened.text) }
    var rollingBack by remember { mutableStateOf<MemoryVersion?>(null) }
    Dialog(onDismissRequest = vm::closeMemoryText, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Column(
            Modifier.fillMaxSize().background(ArtyColors.Ink).padding(16.dp).verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text("Memory as text", style = MaterialTheme.typography.titleLarge)
            Text(vm.memoryTextStatus ?: MEMORY_TEXT_HELP, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
            OutlinedTextField(
                value = text, onValueChange = { text = it }, textStyle = MONOSPACE, colors = artyFieldColors(),
                label = { Text("Everything Arty remembers about you") },
                modifier = Modifier.fillMaxWidth().heightIn(min = 280.dp),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ArtyOutlinedButton(onClick = { vm.saveMemoryText(text) }, enabled = !vm.loading) { Text("Save") }
                ArtyTextButton("History", onClick = vm::loadMemoryVersions, enabled = !vm.loading)
                ArtyTextButton("Close", onClick = vm::closeMemoryText, colour = ArtyColors.TextDim)
            }
            vm.memoryTextUnsaved?.let { unsaved ->
                Text("Your unsaved text (copy what you need)", style = MaterialTheme.typography.titleSmall)
                OutlinedTextField(value = unsaved, onValueChange = { }, readOnly = true, textStyle = MONOSPACE, colors = artyFieldColors(),
                    modifier = Modifier.fillMaxWidth())
            }
            vm.memoryVersions.forEach { version -> VersionRow(vm, version, onRollBack = { rollingBack = it }) }
        }
    }
    vm.memoryTextConfirm?.let { asked ->
        AlertDialog(
            onDismissRequest = vm::keepMemoryText,
            title = { Text(MemoryText.outcome(asked)) },
            confirmButton = { ArtyTextButton("Remove them", onClick = { vm.removeMemoryFacts(text) }) },
            dismissButton = { ArtyTextButton("Keep", onClick = vm::keepMemoryText, colour = ArtyColors.TextDim) },
        )
    }
    rollingBack?.let { version ->
        AlertDialog(
            onDismissRequest = { rollingBack = null },
            title = { Text("Roll back to #${version.id}?") },
            text = { Text("Arty's memory goes back to how it was then, for every chat on every app. The rollback is kept as a new version, so it can be undone.") },
            confirmButton = { ArtyTextButton("Roll back", onClick = { vm.rollbackMemory(version, text); rollingBack = null }) },
            dismissButton = { ArtyTextButton("Keep", onClick = { rollingBack = null }, colour = ArtyColors.TextDim) },
        )
    }
}

@Composable
private fun VersionRow(vm: ArtyViewModel, version: MemoryVersion, onRollBack: (MemoryVersion) -> Unit) {
    val savedAt = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT).format(Date((version.time * MILLIS_PER_SECOND).toLong()))
    Column(Modifier.fillMaxWidth().background(ArtyColors.Surface).padding(10.dp)) {
        Text(MemoryText.summary(version), style = MaterialTheme.typography.bodyMedium)
        Text(savedAt, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextFaint)
        val shown = vm.shownMemoryVersion
        if (shown != null && shown.first.id == version.id) {
            Text(shown.second.ifEmpty { "(empty)" }, style = MONOSPACE, color = ArtyColors.TextDim, modifier = Modifier.padding(vertical = 6.dp))
            ArtyTextButton("Roll back", onClick = { onRollBack(version) })
        } else {
            ArtyTextButton("View", onClick = { vm.showMemoryVersion(version) })
        }
    }
}
