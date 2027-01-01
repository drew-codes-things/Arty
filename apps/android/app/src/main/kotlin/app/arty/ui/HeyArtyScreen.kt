package app.arty.ui

import android.Manifest
import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import app.arty.HeyArtyViewModel
import app.arty.OwnVoiceView
import app.arty.core.HeyArtyWords
import app.arty.core.OwnVoiceWords
import app.arty.notify.NotificationSwitches
import app.arty.wake.HeyArty
import app.arty.wake.NameNotices

private const val ANY_FILE = "*/*"
private const val NOTICE_ASSET = "licences/NOTICE"
private val PARTS_ASSETS = listOf("licences/onnxruntime-1.32.0-ThirdPartyNotices.txt", "licences/LICENSE")
private const val LICENCES = "Licences of the listening parts"

class HeyArtyActions(
    val switch: (Boolean) -> Unit = {},
    val openNoticeSettings: () -> Unit = {},
    val followOnlyMe: (Boolean) -> Unit = {},
    val pickModel: () -> Unit = {},
    val fetchModel: () -> Unit = {},
    val stopFetching: () -> Unit = {},
    val deleteModel: () -> Unit = {},
    val teach: () -> Unit = {},
    val read: () -> Unit = {},
    val stopTeaching: () -> Unit = {},
    val forget: () -> Unit = {},
)

@Composable
fun HeyArtyScreen() {
    val context = LocalContext.current
    val screen: HeyArtyViewModel = viewModel()
    var areNoticesOff by remember { mutableStateOf(false) }
    val askMicrophone = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) screen.switch(true) else screen.microphoneRefused()
    }
    val pickModel = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { file: Uri? -> file?.let(screen::takeModel) }
    fun look() {
        screen.refresh()
        areNoticesOff = !NameNotices.canShowListening(context)
    }
    LaunchedEffect(HeyArty.status) { look() }
    LifecycleResumeEffect(Unit) {
        look()
        onPauseOrDispose { screen.stopLesson() }
    }
    HeyArtyPage(
        screen.isOn, HeyArty.status, areNoticesOff, screen.ownVoice.copy(fetched = screen.fetched, isOnWifi = screen.isOnWifi),
        HeyArtyActions(
            switch = { on -> if (on && !HeyArty.mayListen(context)) askMicrophone.launch(Manifest.permission.RECORD_AUDIO) else screen.switch(on) },
            openNoticeSettings = { NotificationSwitches.openAppNotificationSettings(context) },
            followOnlyMe = screen::followOnlyMe, pickModel = { pickModel.launch(ANY_FILE) }, teach = screen::beginLesson, read = screen::readSentence,
            stopTeaching = screen::stopLesson, fetchModel = screen::fetchModel, stopFetching = screen::stopFetching, deleteModel = screen::deleteModel, forget = screen::forgetVoice,
        ),
        remember { paragraphsIn(context, NOTICE_ASSET) },
        readParts = { PARTS_ASSETS.flatMap { paragraphsIn(context, it) } },
    )
}

private fun paragraphsIn(context: Context, asset: String): List<String> = context.assets.open(asset).bufferedReader().use { it.readText() }.trim().split("\n\n")

@Composable
fun HeyArtyPage(isOn: Boolean, status: String, areNoticesOff: Boolean, ownVoice: OwnVoiceView, actions: HeyArtyActions, licences: List<String>, readParts: () -> List<String> = { emptyList() }) {
    var isReadingParts by remember { mutableStateOf(false) }
    if (isReadingParts) PartsNotices(remember { readParts() }) { isReadingParts = false }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(HeyArtyWords.TITLE, style = MaterialTheme.typography.titleLarge, modifier = Modifier.semantics { heading() })
        HeyArtyWords.BEFORE_YOU_SWITCH_IT_ON.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
        SwitchLine(HeyArtyWords.SWITCH, isOn, isEnabled = true, actions.switch)
        Text(status, style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        if (areNoticesOff) {
            AlertLine(HeyArtyWords.NOTICES_OFF)
            ArtyButton(onClick = actions.openNoticeSettings) { Text(HeyArtyWords.OPEN_NOTICE_SETTINGS) }
        }
        HeyArtyWords.WHAT_IT_DOES.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
        if (isOn || ownVoice.isKept || ownVoice.hasModel) OwnVoicePart(isOn, ownVoice, actions)
        FoldedList(LICENCES, licences)
        ArtyQuietButton(onClick = { isReadingParts = true }) { Text(HeyArtyWords.PARTS_TITLE) }
    }
}

@Composable
internal fun PartsNotices(paragraphs: List<String>, onClose: () -> Unit) = ArtyFullScreen(onClose) {
    Surface(Modifier.fillMaxSize()) {
        LazyColumn(Modifier.safeDrawingPadding(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item { ArtyQuietButton(onClick = onClose) { Text("Close") } }
            item { Text(HeyArtyWords.PARTS_TITLE, style = MaterialTheme.typography.titleLarge, modifier = Modifier.semantics { heading() }) }
            items(paragraphs) { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

@Composable
private fun SwitchLine(label: String, isOn: Boolean, isEnabled: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().toggleable(isOn, enabled = isEnabled, role = Role.Switch, onValueChange = onChange), verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f).padding(end = 12.dp), style = MaterialTheme.typography.bodyLarge)
        Switch(checked = isOn, onCheckedChange = null, enabled = isEnabled, modifier = Modifier.padding(vertical = 8.dp))
    }
}

@Composable
private fun OwnVoicePart(isListening: Boolean, voice: OwnVoiceView, actions: HeyArtyActions) {
    Text(OwnVoiceWords.TITLE, style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
    listOf(OwnVoiceWords.WHAT_IT_DOES, OwnVoiceWords.LONGER_SENTENCE, OwnVoiceWords.NOT_A_PASSWORD).forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
    SwitchLine("Follow only my voice", voice.isOn, isEnabled = voice.isOn || voice.note == null, actions.followOnlyMe)
    voice.note?.let { AlertLine(it) }
    voice.said?.let { AlertLine(it) }
    if (!voice.hasModel) {
        ModelToGet(voice, actions)
    } else if (isListening) {
        Lesson(voice, actions)
    }
    if (voice.isKept) ArtyQuietButton(onClick = actions.forget) { Text("Forget my voice") }
    if (voice.hasModel && voice.isOn) Text(OwnVoiceWords.SWITCH_OFF_TO_DELETE, style = MaterialTheme.typography.bodyMedium)
    if (voice.hasModel && !voice.isOn) ArtyQuietButton(onClick = actions.deleteModel, enabled = !voice.isWorking) { Text(OwnVoiceWords.DELETE_MODEL) }
}

@Composable
private fun ModelToGet(voice: OwnVoiceView, actions: HeyArtyActions) {
    Text(OwnVoiceWords.HOW_TO_GET_THE_MODEL, style = MaterialTheme.typography.bodyMedium)
    if (voice.fetched != null) {
        Text(OwnVoiceWords.fetched(voice.fetched), style = MaterialTheme.typography.bodyMedium)
        ArtyQuietButton(onClick = actions.stopFetching) { Text(OwnVoiceWords.STOP_FETCHING) }
        return
    }
    Text(if (voice.isOnWifi) OwnVoiceWords.ON_WIFI else OwnVoiceWords.NOT_ON_WIFI, style = MaterialTheme.typography.bodyMedium)
    ArtyButton(onClick = actions.fetchModel, enabled = !voice.isWorking) { Text(OwnVoiceWords.FETCH) }
    Text(OwnVoiceWords.HOW_TO_PICK, style = MaterialTheme.typography.bodyMedium)
    ArtyQuietButton(onClick = actions.pickModel, enabled = !voice.isWorking) { Text(OwnVoiceWords.PICK) }
}

@Composable
private fun Lesson(voice: OwnVoiceView, actions: HeyArtyActions) {
    if (voice.sentence == null) {
        Text("${OwnVoiceWords.NEVER_KEPT} ${OwnVoiceWords.SENTENCES_ARE_NOT_CHECKED}", style = MaterialTheme.typography.bodyMedium)
        ArtyQuietButton(onClick = actions.teach, enabled = !voice.isWorking) { Text(if (voice.isKept) "Teach my voice again" else "Teach my voice") }
        return
    }
    Card(ArtyColors.Signal) {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Press the button, then read this in your normal voice:", style = MaterialTheme.typography.bodyMedium)
            Text(voice.sentence, style = MaterialTheme.typography.titleMedium)
            ArtyButton(onClick = actions.read, enabled = !voice.isWorking) { Text(if (voice.isWorking) "Listening..." else "Read it now") }
            ArtyQuietButton(onClick = actions.stopTeaching) { Text("Stop the lesson") }
        }
    }
}
