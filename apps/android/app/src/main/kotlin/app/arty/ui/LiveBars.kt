package app.arty.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.RatingReason
import app.arty.core.HeldView
import app.arty.core.Ratings
import kotlinx.coroutines.delay

@Composable
fun UndoBar(vm: ArtyViewModel) {
    val snapshot = vm.held
    if (snapshot.items.isEmpty()) return
    val announcement = remember(snapshot.items.map { it.id }) { HeldView.announcement(snapshot.items) }
    var nowMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(snapshot) {
        while (snapshot.items.any { !HeldView.pastCountdown(it, (nowMs - snapshot.receivedAtMs) / MS_PER_SECOND) }) {
            nowMs = System.currentTimeMillis()
            delay(COUNTDOWN_TICK_MS)
        }
    }
    Column(
        Modifier.fillMaxWidth().background(ArtyColors.Surface).padding(horizontal = 16.dp, vertical = 4.dp)
            .semantics { liveRegion = LiveRegionMode.Polite; contentDescription = announcement },
    ) {
        snapshot.items.forEach { item ->
            key(item.id) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        HeldView.line(item, (nowMs - snapshot.receivedAtMs) / MS_PER_SECOND),
                        style = MaterialTheme.typography.bodyMedium,
                        modifier = Modifier.weight(1f),
                    )
                    ArtyTextButton("Undo", onClick = { vm.undo(item) })
                }
            }
        }
    }
}

private const val COUNTDOWN_TICK_MS = 250L
private const val MS_PER_SECOND = 1000.0

@Composable
fun WaitNote(vm: ArtyViewModel) {
    val note = vm.waitNote ?: return
    Text(
        note,
        style = MaterialTheme.typography.labelSmall,
        color = ArtyColors.TextDim,
        modifier = Modifier.fillMaxWidth().background(ArtyColors.Surface).padding(horizontal = 16.dp, vertical = 6.dp)
            .semantics { liveRegion = LiveRegionMode.Polite },
    )
}

@Composable
fun RatingButtons(vm: ArtyViewModel, index: Int, rating: String?) {
    Row(horizontalArrangement = Arrangement.spacedBy(0.dp)) {
        val busy = vm.ratingBusy(index)
        RatingButton("👍", "Good reply", rating == Ratings.UP, !busy) { vm.rate(index, Ratings.UP) }
        RatingButton("👎", "Bad reply", rating == Ratings.DOWN, !busy) { vm.rate(index, Ratings.DOWN) }
    }
}

@Composable
private fun RatingButton(symbol: String, description: String, chosen: Boolean, enabled: Boolean, onClick: () -> Unit) {
    ArtyIconButton(onClick = onClick, enabled = enabled, modifier = Modifier.size(36.dp).semantics { contentDescription = if (chosen) "$description, chosen" else description }) {
        Text(symbol, style = MaterialTheme.typography.bodyMedium, color = if (chosen) ArtyColors.Text else ArtyColors.TextFaint,
            modifier = Modifier.padding(0.dp))
    }
}

@Composable
fun ReasonForm(vm: ArtyViewModel, asked: RatingReason, isBusy: Boolean) {
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        OutlinedTextField(
            value = vm.openReason.typed, onValueChange = vm.openReason::type,
            label = { Text(Ratings.reasonQuestion(asked.rating)) },
            shape = MaterialTheme.shapes.small,
            colors = artyFieldColors(),
            modifier = Modifier.fillMaxWidth(),
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ArtyButton(onClick = { vm.sendReason(asked) }, enabled = !isBusy) { Text("Send") }
            ArtyTextButton("Skip", onClick = vm.openReason::close, colour = ArtyColors.TextDim)
        }
    }
}
