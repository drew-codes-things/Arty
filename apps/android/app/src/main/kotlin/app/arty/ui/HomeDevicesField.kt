package app.arty.ui

import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.arty.SettingsViewModel
import app.arty.core.DevicesDraft
import app.arty.core.HomeDevice
import app.arty.core.HomeListing
import app.arty.core.ServerSetting

private const val SHOWN_AT_ONCE = 50

@Composable
internal fun HomeDevicesField(home: HomeListing, setting: ServerSetting, draft: DevicesDraft, settings: SettingsViewModel) {
    var typed by remember { mutableStateOf("") }
    var most by remember { mutableIntStateOf(SHOWN_AT_ONCE) }
    if (setting.help.isNotEmpty()) Notice(setting.help)
    if (!home.answers) AlertLine(home.whyNoList)
    home.notes.forEach { Notice(it) }
    if (home.answers && home.devices.isEmpty()) Notice(HomeListing.NO_DEVICES)
    val found = home.found(typed)
    if (home.hasSearch) {
        val search = { text: String ->
            typed = text
            most = SHOWN_AT_ONCE
            settings.touched()
        }
        TextLine(HomeListing.SEARCH, typed, search)
        Notice(home.countWords(typed, found.size), Modifier.semantics { liveRegion = LiveRegionMode.Polite })
    }
    val problems = settings.placed.entries
    val refused = home.devices.filter { "${setting.name}/${it.id}" in problems }
    (refused + (found - refused.toSet()).take(most)).forEach { device ->
        val entry = "${setting.name}/${device.id}"
        key(device.id) {
            DeviceCard(device, draft, problems[entry], Modifier.broughtIntoView(settings.placed.takeIf { it.first == entry })) { settings.change(setting.name, it) }
        }
    }
    if (found.size > most) ArtyQuietButton(onClick = { most += SHOWN_AT_ONCE }) { Text("Show more devices") }
}

@Composable
private fun DeviceCard(device: HomeDevice, draft: DevicesDraft, problem: String?, modifier: Modifier, onChange: (DevicesDraft) -> Unit) {
    val isUsed = draft.isUsed(device.id)
    Card(if (isUsed) ArtyColors.Signal else ArtyColors.TextDim, modifier) {
        Text(device.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
        Text(device.facts, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        Text(device.may, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp))
        SwitchRow("Arty may use ${device.name}", isUsed, { onChange(draft.withUse(device.id, it)) })
        if (isUsed && device.change.isNotEmpty()) SwitchRow(device.change, draft.mayChange(device.id), { onChange(draft.withChange(device.id, it)) })
        problem?.let { AlertLine(it) }
    }
}
