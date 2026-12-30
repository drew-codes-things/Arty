package app.arty.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import app.arty.SettingsViewModel
import app.arty.core.ConnectionCard
import app.arty.core.Connections
import app.arty.core.ConnectionsDraft
import app.arty.core.ModelDraft
import app.arty.core.ServerSetting
import app.arty.core.SettingsGroup
import java.util.UUID

private const val HEADER_LINES = 2

@Composable
internal fun ConnectionsField(view: SettingsGroup, setting: ServerSetting, draft: ConnectionsDraft, settings: SettingsViewModel) {
    SettingTitle(setting.label)
    draft.cards.forEach { card -> key(card.uid) { ConnectionItem(view, setting, card, settings) } }
    ArtyQuietButton(onClick = { settings.addConnection(setting.name) }) { Text("Add a connection") }
}

@Composable
private fun ConnectionItem(view: SettingsGroup, setting: ServerSetting, card: ConnectionCard, settings: SettingsViewModel) {
    val entry = "${setting.name}/${card.shortName.trim()}"
    val own = settings.cardProblem?.takeIf { it.uid == card.uid }
    val problem = own?.message ?: settings.placed.entries[entry]
    val reason = own ?: settings.placed.takeIf { it.first == entry }
    var isOpen by remember { mutableStateOf(card.saved == null) }
    LaunchedEffect(problem) { if (problem != null) isOpen = true }
    Card(if (problem != null) ArtyColors.Caution else ArtyColors.TextDim, Modifier.broughtIntoView(reason)) {
        problem?.let { AlertLine(it) }
        Folded(Connections.title(card), isOpen, { isOpen = !isOpen }) {
            ConnectionInputs(view, card) { settings.changeCard(setting.name, it) }
            ConnectionButtons(card, settings) { settings.removeCard(setting.name, card) }
        }
    }
}

@Composable
private fun ConnectionInputs(view: SettingsGroup, card: ConnectionCard, onChange: (ConnectionCard) -> Unit) {
    if (card.saved == null) TextLine("Short name (small letters, digits and -)", card.shortName, { onChange(card.copy(shortName = it)) })
    TextLine("Name", card.name, { onChange(card.copy(name = it)) })
    TextLine("Address", card.address, { onChange(card.copy(address = it)) }, hint = "https://api.example.com/v1", keyboard = KeyboardType.Uri)
    PickLine("How it talks", view.styles.map { it to Connections.styleWords(it) }, card.style) { onChange(card.copy(style = it)) }
    TextLine("Key", card.key, { onChange(card.copy(key = it)) }, hint = if (card.hasSavedKey) Connections.KEY_KEPT else Connections.KEY_NEEDED, isSecret = true)
    Notice(Connections.headersLabel(card))
    TextLine("Extra headers", card.headers, { onChange(card.copy(headers = it)) }, isSecret = true, lines = HEADER_LINES)
    card.models.forEach { model ->
        key(model.uid) {
            ModelInputs(
                model, onChange = { changed -> onChange(card.copy(models = card.models.map { if (it.uid == changed.uid) changed else it })) },
                onRemove = { onChange(card.copy(models = card.models - model)) },
            )
        }
    }
    ArtyQuietButton(onClick = { onChange(card.copy(models = card.models + ModelDraft(UUID.randomUUID().toString()))) }) { Text("Add a model") }
    TextLine("Most it may cost in a month (empty means no limit)", card.cap, { onChange(card.copy(cap = it)) }, keyboard = KeyboardType.Decimal)
    TextLine("Seconds to wait for an answer", card.timeout, { onChange(card.copy(timeout = it)) }, keyboard = KeyboardType.Decimal)
    PickLine("Name of its reply limit", view.replyLimitFields.map { it to it }, card.limitField) { onChange(card.copy(limitField = it)) }
}

@Composable
private fun ModelInputs(model: ModelDraft, onChange: (ModelDraft) -> Unit, onRemove: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        SettingTitle("Model")
        TextLine("Model name at the service", model.model, { onChange(model.copy(model = it)) })
        TextLine("Name you see", model.label, { onChange(model.copy(label = it)) })
        TextLine("Price of a million tokens it reads", model.inputPrice, { onChange(model.copy(inputPrice = it)) }, keyboard = KeyboardType.Decimal)
        TextLine("Price of a million tokens it writes", model.outputPrice, { onChange(model.copy(outputPrice = it)) }, keyboard = KeyboardType.Decimal)
        ArtyQuietButton(onClick = onRemove) { Text("Remove this model") }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ConnectionButtons(card: ConnectionCard, settings: SettingsViewModel, onRemove: () -> Unit) {
    val test = settings.tests[card.uid]
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        ArtyQuietButton(onClick = { settings.test(card) }, enabled = test?.isRunning != true) { Text("Test this connection") }
        ArtyQuietButton(onClick = onRemove) { Text("Remove this connection") }
    }
    test?.let { Notice(it.message, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
    if (test != null && test.questions.isNotEmpty()) ArtyQuietButton(onClick = { settings.test(card, test.questions) }) { Text("Yes, test it") }
}
