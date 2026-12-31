package app.arty.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import app.arty.SettingsViewModel
import app.arty.core.EngineModels
import app.arty.core.ModelDownload
import app.arty.core.ShelfModel
import app.arty.core.ShelfOffer

@Composable
internal fun ShelfPage(listing: EngineModels, settings: SettingsViewModel) {
    listing.notices.forEach { Notice(it) }
    listing.lastLine?.let { if (listing.hasFailedDownload) AlertLine(it) else Notice(it) }
    if (listing.cardLines.isNotEmpty()) ShelfCard(EngineModels.CARDS, listing.cardLines) {}
    if (listing.cardNotice.isNotEmpty()) Notice(listing.cardNotice)
    ShelfHeading(EngineModels.ON_DISK)
    if (listing.models.isEmpty()) Notice(EngineModels.NONE_HERE)
    listing.models.forEachIndexed { row, model -> ModelCard(row, model, listing, settings) }
    if (listing.downloading != null) FollowedDownload(listing, settings) else Offers(listing, settings)
    if (listing.limits.isNotEmpty()) FoldedList(EngineModels.LIMITS, listing.limits)
}

@Composable
private fun Offers(listing: EngineModels, settings: SettingsViewModel) {
    ShelfHeading(EngineModels.TO_DOWNLOAD)
    listing.offerNotices.forEach { Notice(it) }
    listing.offers.forEachIndexed { row, offer -> OfferCard(row, offer, listing, settings) }
    if (listing.leftOut.isNotEmpty()) FoldedList(EngineModels.LEFT_OUT, listing.leftOut)
}

@Composable
private fun ShelfHeading(words: String) = Text(words, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })

@Composable
private fun ShelfCard(title: String, lines: List<String>, answer: @Composable () -> Unit) {
    Card(ArtyColors.Signal) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            ShelfHeading(title)
            lines.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
            answer()
        }
    }
}

@Composable
private fun ModelCard(row: Int, model: ShelfModel, listing: EngineModels, settings: SettingsViewModel) = ShelfCard(model.label, listing.lines(model)) {
    if (model.cardChoices.isNotEmpty()) CardChoices(row, model, listing, settings)
    ArtyQuietButton(
        onClick = { settings.removeModel(model.name) }, enabled = listing.canRemove(model) && !settings.isSending,
        modifier = Modifier.semantics { contentDescription = "Remove ${model.name}" },
    ) { Text("Remove") }
    PlainAnswer(settings, SettingsViewModel.rowStep(row), "Yes, remove it")
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CardChoices(row: Int, model: ShelfModel, listing: EngineModels, settings: SettingsViewModel) {
    Text(EngineModels.PICK_A_CARD, style = MaterialTheme.typography.bodyMedium)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        model.cardChoices.forEach { choice ->
            ArtyQuietButton(
                onClick = { settings.chooseCard(model.name, choice.card) }, enabled = !choice.isNow && listing.canChange && !settings.isSending,
                modifier = Modifier.semantics {
                    selected = choice.isNow
                    contentDescription = "${choice.words}, for ${model.name}"
                },
            ) { Text(choice.words) }
        }
    }
    PlainAnswer(settings, settings.cardStep(row), "Yes, change it")
}

@Composable
private fun OfferCard(row: Int, offer: ShelfOffer, listing: EngineModels, settings: SettingsViewModel) = ShelfCard(offer.name, offer.lines) {
    if (offer.whyNot.isNotEmpty()) {
        Notice(offer.whyNot)
    } else {
        ArtyQuietButton(
            onClick = { settings.downloadModel(offer.name) }, enabled = listing.canChange && !settings.isSending,
            modifier = Modifier.semantics { contentDescription = "Download ${offer.name}" },
        ) { Text("Download") }
    }
    PlainAnswer(settings, settings.offerStep(row), "Yes, download it")
}

@Composable
private fun FollowedDownload(listing: EngineModels, settings: SettingsViewModel) {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(listing) { lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { settings.followDownload() } }
    settings.modelDownload?.let { RunningCard(it, settings) }
}

@Composable
private fun RunningCard(download: ModelDownload, settings: SettingsViewModel) =
    ShelfCard("Download", listOf(if (settings.isDownloadOutOfSight) EngineModels.LOST else download.words)) {
        ArtyQuietButton(onClick = { settings.cancelDownload(download.name) }, enabled = !settings.isSending) { Text("Cancel the download") }
        StepAnswer(settings, SettingsViewModel.NORMAL)
    }
