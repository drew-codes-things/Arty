package app.arty.ui

import android.util.Log
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import app.arty.core.ArtyException
import app.arty.core.DrawnPicture
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection

private const val LOG_TAG = "ArtyPictures"
private const val COULDNT_STOP = "Arty couldn't be asked to stop. Try again."

internal class FollowedPicture(val picture: DrawnPicture, val file: File? = null)

internal suspend fun followPicture(
    id: String, media: ArtyMedia, onNews: (DrawnPicture) -> Unit, pause: suspend () -> Unit = { delay(DrawnPicture.POLL_MS) },
): FollowedPicture {
    while (true) {
        try {
            val picture = media.picture(id)
            onNews(picture)
            if (picture.done) return FollowedPicture(picture, media.pictureFile(id))
            if (!picture.beingMade) return FollowedPicture(picture)
        } catch (error: ArtyException) {
            if (error.status == HttpURLConnection.HTTP_NOT_FOUND) return FollowedPicture(DrawnPicture.gone(id).also(onNews))
        } catch (error: IOException) {
            Log.w(LOG_TAG, "a picture could not be stored yet: ${error.javaClass.simpleName}")
        }
        pause()
    }
}

@Composable
fun PictureBlock(id: String) {
    val media = LocalArtyMedia.current ?: return
    val scope = rememberCoroutineScope()
    var looks by remember(id) { mutableIntStateOf(0) }
    var picture by remember(id) { mutableStateOf(DrawnPicture.waiting(id)) }
    var preview by remember(id) { mutableStateOf<ImageBitmap?>(null) }
    var stopProblem by remember(id) { mutableStateOf("") }
    LaunchedEffect(id, looks) {
        val file = followPicture(id, media, onNews = { picture = it }).file ?: return@LaunchedEffect
        preview = withContext(Dispatchers.IO) { decodePicture(file) }
    }
    val shown = preview
    if (shown == null) {
        Column(Modifier.padding(top = 6.dp)) {
            Text(picture.line.takeUnless { picture.done } ?: "Loading the picture...", style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            if (picture.beingMade) TextButton(onClick = {
                scope.launch {
                    try {
                        media.stopPicture(id)
                        stopProblem = ""
                        looks += 1
                    } catch (error: ArtyException) {
                        stopProblem = COULDNT_STOP
                    }
                }
            }) { Text("Stop drawing", color = ArtyColors.SignalText) }
            if (picture.beingMade && stopProblem.isNotEmpty()) Text(stopProblem, style = MaterialTheme.typography.bodyMedium, color = ArtyColors.Caution)
        }
        return
    }
    Column(Modifier.padding(top = 6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Picture(picture.description, shown)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(picture.madeBy, style = MaterialTheme.typography.labelMedium, color = ArtyColors.TextDim, maxLines = 1,
                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            TextButton(onClick = { media.savePicture(picture) }) {
                Icon(ArtyIcons.Save, contentDescription = null, modifier = Modifier.size(16.dp), tint = ArtyColors.SignalText)
                Text(" Save picture", color = ArtyColors.SignalText)
            }
        }
    }
}
