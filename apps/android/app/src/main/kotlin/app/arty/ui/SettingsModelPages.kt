package app.arty.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.arty.SettingsViewModel
import app.arty.core.ExtraRuntime
import app.arty.core.ExtraRuntimes
import app.arty.core.OnlineModel
import app.arty.core.OnlineTrust
import app.arty.core.SettingsStep

@Composable
internal fun TrustPage(models: List<OnlineModel>, settings: SettingsViewModel) {
    Notice(OnlineTrust.ABOUT)
    if (models.isEmpty()) Notice(OnlineTrust.NONE_ADDED)
    models.forEachIndexed { row, model ->
        SwitchRow("${model.label} (${model.providerName})", model.isTrusted, { settings.trust(model, it) }, enabled = !settings.isSending)
        StepAnswer(settings, SettingsViewModel.rowStep(row))
    }
}

@Composable
internal fun ExtraRuntimesPage(listing: ExtraRuntimes, model: String, settings: SettingsViewModel) {
    val hasModel = listing.models.any { it.first == model }
    Notice(ExtraRuntimes.ABOUT)
    listing.installLine?.let { if (listing.hasFailedInstall) AlertLine(it) else Notice(it) }
    listing.switchLine?.let { Notice(it) }
    PickLine("For which model", listOf("" to ExtraRuntimes.NO_MODEL) + listing.models, model, settings::openExtras)
    if (!hasModel) Notice(ExtraRuntimes.PICK_FIRST)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        ArtyQuietButton(onClick = { settings.checkExtras(model) }, enabled = !settings.isSending) { Text("Check again") }
        ArtyQuietButton(onClick = { settings.useNormalRuntime(model, listing.labelOf(model)) }, enabled = hasModel && !settings.isSending, modifier = Modifier.weight(1f)) {
            Text("Back to the normal runtime")
        }
    }
    StepAnswer(settings, SettingsViewModel.NORMAL)
    listing.readAt?.let { Notice("The engine last read this machine: ${time(it)}") }
    listing.bestLine?.let { Notice(it) }
    listing.runtimes.forEachIndexed { row, runtime -> RuntimeCard(row, runtime, listing, model, settings) }
}

@Composable
private fun RuntimeCard(row: Int, runtime: ExtraRuntime, listing: ExtraRuntimes, model: String, settings: SettingsViewModel) {
    Card(if (runtime.isGreyedOut || runtime.isNotReady) ArtyColors.TextFaint else ArtyColors.Signal) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(runtime.name, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
            val marks = listing.marks(runtime).joinToString(", ")
            val lines = listOf(marks, runtime.summary, listing.whyBest(runtime), runtime.usedBy(listing::labelOf)) + runtime.wentBack(listing::labelOf) + runtime.notes + runtime.needs
            lines.filter { it.isNotEmpty() }.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
            runtime.facts.forEach { Notice(it) }
            RuntimeButton(runtime, listing, model, settings)
            InstallAnswer(settings, SettingsViewModel.rowStep(row))
        }
    }
}

@Composable
private fun RuntimeButton(runtime: ExtraRuntime, listing: ExtraRuntimes, model: String, settings: SettingsViewModel) {
    if (runtime.isInstalled) {
        ArtyQuietButton(
            onClick = { settings.useRuntime(runtime, model, listing.labelOf(model)) }, enabled = listing.canUse(runtime, model) && !settings.isSending,
            modifier = Modifier.semantics { contentDescription = "Use ${runtime.name} for this model" },
        ) { Text("Use for this model") }
    } else {
        ArtyQuietButton(
            onClick = { settings.installRuntime(runtime) }, enabled = listing.canInstall(runtime) && !settings.isSending,
            modifier = Modifier.semantics { contentDescription = "Install ${runtime.name}" },
        ) { Text("Install") }
    }
}

@Composable
private fun InstallAnswer(settings: SettingsViewModel, id: Long) = PlainAnswer(settings, id, "Yes, install it")

@Composable
internal fun PlainAnswer(settings: SettingsViewModel, id: Long, yes: String) {
    val asked = settings.steps[id] as? SettingsStep.AskYes ?: return StepAnswer(settings, id)
    Column(Modifier.broughtIntoView(asked), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        asked.sentences.forEach { AlertLine(it) }
        ArtyButton(onClick = { settings.sayYes(id, "") }, enabled = !settings.isSending) { Text(yes) }
        ArtyQuietButton(onClick = { settings.sayNo(id) }) { Text("No, leave it") }
    }
}
