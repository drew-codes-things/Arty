package app.arty.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.core.LaterItem
import app.arty.core.LaterJob
import app.arty.core.LaterView
import app.arty.core.ShareView
import kotlinx.coroutines.delay

private const val LATER_REFRESH_MS = 15_000L

@Composable
fun LaterScreen(vm: ArtyViewModel) {
    LaunchedEffect(Unit) {
        vm.refreshLater()
        vm.refreshShares()
    }
    val keepRefreshing = LaterView.anyInProgress(vm.later, vm.laterJobs) && vm.foreground
    LaunchedEffect(keepRefreshing) {
        while (keepRefreshing) {
            delay(LATER_REFRESH_MS)
            vm.refreshLater()
        }
    }
    CompositionLocalProvider(LocalUriHandler provides rememberArtyLinks(vm)) { LaterColumn(vm) }
}

@Composable
private fun LaterColumn(vm: ArtyViewModel) {
    Column(Modifier.fillMaxSize()) {
        ScreenHeader("Answer later", vm.loading, vm::refreshLater)
        Text(
            "When Arty's computer is busy, Arty can offer to answer a question once it's free. Say yes in the chat and it appears here, and in Updates when it's ready.",
            style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim,
            modifier = Modifier.padding(16.dp),
        )
        if (vm.later.isEmpty() && vm.laterJobs.isEmpty() && !vm.loading) EmptyState("Nothing is waiting and nothing has been answered later yet.")
        LazyColumn(contentPadding = PaddingValues(12.dp, 0.dp, 12.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(vm.later, key = { it.id }) { item -> LaterCard(item, vm, onCancel = { vm.cancelLater(item) }) }
            if (vm.laterJobs.isNotEmpty()) item(key = "jobs") { Text("Jobs", style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(start = 4.dp, top = 8.dp)) }
            items(vm.laterJobs, key = { "job-${it.id}" }) { job -> JobCard(job, onCancel = { vm.cancelJob(job) }) }
            item(key = "shared-links") { SharedLinks(vm) }
        }
    }
}

@Composable
private fun LaterCard(item: LaterItem, vm: ArtyViewModel, onCancel: () -> Unit) {
    Card(ArtyColors.Signal) {
        LaterHead(LaterView.state(item), item.created)
        Text(item.message, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(top = 4.dp))
        item.answer?.let { Column(Modifier.padding(top = 8.dp)) { MarkdownText(it) } }
        if (LaterView.canCancel(item)) {
            Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                if (LaterView.canGoFirst(item)) {
                    ArtyTextButton("Answer next", onClick = { vm.answerNext(item) }, modifier = Modifier.semantics { contentDescription = "Answer next: ${item.message}" })
                }
                ArtyTextButton("Cancel", onClick = onCancel, colour = ArtyColors.TextDim)
            }
        }
        if (ShareView.canShare(item)) ShareControls(ShareView.LATER, item.id, vm)
    }
}

@Composable
private fun JobCard(job: LaterJob, onCancel: () -> Unit) {
    Card(ArtyColors.TextDim) {
        LaterHead(LaterView.state(job), job.created)
        Text(job.title, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(top = 4.dp))
        job.answer?.let { Column(Modifier.padding(top = 8.dp)) { MarkdownText(it) } }
        if (LaterView.canCancel(job)) TwoStepButton("Cancel", "Tap again to cancel", enabled = true, onConfirm = onCancel, isQuiet = true)
    }
}

@Composable
private fun LaterHead(state: String, created: Double) {
    Text(state, style = KickerStyle, color = ArtyColors.TextDim)
    if (created > 0) Text(time(created), style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
}
