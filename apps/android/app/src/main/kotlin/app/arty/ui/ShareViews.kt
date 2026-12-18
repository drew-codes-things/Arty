package app.arty.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.core.ShareLink
import app.arty.core.ShareView
import java.text.DateFormat
import java.util.Date

private const val MILLIS_PER_SECOND = 1000

private fun until(link: ShareLink): String =
    "Works until " + DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date((link.expires * MILLIS_PER_SECOND).toLong()))

private fun copyLink(context: Context, url: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    clipboard.setPrimaryClip(ClipData.newPlainText("Arty share link", url))
}

@Composable
fun ShareControls(kind: String, sourceId: String, vm: ArtyViewModel) {
    val made = vm.madeShares[ShareView.key(kind, sourceId)]
    if (made != null) {
        MadeShare(made, vm)
        return
    }
    var choosing by remember { mutableStateOf(false) }
    if (!choosing) {
        ArtyTextButton("Share", onClick = { choosing = true })
        return
    }
    Column(Modifier.padding(top = 6.dp)) {
        Text(ShareView.ONLY_THIS, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        ShareView.LENGTHS.forEach { length ->
            ArtyTextButton("Share for ${length.label}", onClick = { vm.share(kind, sourceId, length.hours) })
        }
    }
}

@Composable
private fun MadeShare(link: ShareLink, vm: ArtyViewModel) {
    val context = LocalContext.current
    Column(Modifier.padding(top = 6.dp)) {
        SelectionContainer { Text(link.url, style = MaterialTheme.typography.bodyMedium) }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            ArtyTextButton("Copy", onClick = { copyLink(context, link.url); vm.notice = "Link copied." })
            ArtyTextButton("Revoke", onClick = { vm.revokeShare(link.id) }, colour = ArtyColors.TextDim)
        }
        Text(until(link), style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        Text(ShareView.reachWords(link.reach), style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        Text(ShareView.SHOWN_ONCE, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextFaint)
    }
}

@Composable
fun SharedLinks(vm: ArtyViewModel) {
    Column(Modifier.padding(top = 12.dp)) {
        Text("Shared links", style = MaterialTheme.typography.titleMedium)
        if (vm.shares.isEmpty()) {
            Text("No live share links.", style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextFaint)
        }
        vm.shares.forEach { link ->
            Card(ArtyColors.TextDim, Modifier.padding(top = 8.dp)) {
                Text(link.title, style = MaterialTheme.typography.bodyLarge)
                Text(until(link), style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
                ArtyTextButton("Revoke", onClick = { vm.revokeShare(link.id) }, colour = ArtyColors.TextDim)
            }
        }
    }
}
