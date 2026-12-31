package app.arty.ui

import android.app.Activity
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import app.arty.SettingsPlace
import app.arty.SettingsViewModel
import app.arty.core.EngineModels
import app.arty.core.ExtraRuntimes
import app.arty.core.OnlineTrust
import app.arty.core.SettingsGroup
import app.arty.core.SettingsOverview
import app.arty.core.SettingsPages
import app.arty.core.SettingsStep
import app.arty.core.SettingsVersion

private const val OPEN_CHEVRON_DEGREES = 90f

@Composable
fun SettingsScreen(onNotice: (String) -> Unit) {
    val settings: SettingsViewModel = viewModel()
    val activity = LocalContext.current as? Activity
    HiddenFromScreenshots()
    LifecycleEventEffect(Lifecycle.Event.ON_START) { settings.show() }
    LifecycleEventEffect(Lifecycle.Event.ON_STOP) {
        if (activity?.isChangingConfigurations != true) settings.dropTyped(SettingsPages.DROPPED_WHILE_AWAY)
    }
    LaunchedEffect(Unit) { settings.dropWhenUntouched() }
    DisposableEffect(Unit) {
        onDispose { if (activity?.isChangingConfigurations != true) settings.leave()?.let(onNotice) }
    }
    LaunchedEffect(settings.said) {
        settings.said?.let(onNotice)
        settings.saidAloud()
    }
    val place = settings.place
    BackHandler(enabled = place != SettingsPlace.Home, onBack = settings::openHome)
    Column(Modifier.fillMaxSize().imePadding().onEveryTouch(settings::touched)) {
        SettingsHeader(titleOf(place), settings.isLoading || settings.isSending)
        key(place, settings.timesDropped) {
            Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (place != SettingsPlace.Home) BackToHome(settings::openHome)
                settings.dropped?.let { AlertLine(it) }
                if (settings.isLoading && !settings.needsKey) Notice(SettingsPages.LOADING)
                settings.problem?.let { LoadProblem(it, settings::openAgain) }
                when (place) {
                    SettingsPlace.Home -> HomePage(settings)
                    SettingsPlace.Earlier -> settings.versions?.let { EarlierPage(it, settings) }
                    SettingsPlace.Trust -> settings.onlineModels?.let { TrustPage(it, settings) }
                    SettingsPlace.Shelf -> settings.shelf?.let { ShelfPage(it, settings) }
                    is SettingsPlace.Extras -> settings.extras?.let { ExtraRuntimesPage(it, place.model, settings) }
                    is SettingsPlace.Group -> settings.group?.let { GroupPage(it, settings) }
                }
            }
        }
    }
}

private fun titleOf(place: SettingsPlace): String = when (place) {
    SettingsPlace.Home -> SettingsPages.TITLE
    SettingsPlace.Earlier -> SettingsPages.EARLIER
    SettingsPlace.Trust -> OnlineTrust.TITLE
    SettingsPlace.Shelf -> EngineModels.TITLE
    is SettingsPlace.Extras -> ExtraRuntimes.TITLE
    is SettingsPlace.Group -> place.label
}

@Composable
private fun SettingsHeader(title: String, isWorking: Boolean) {
    Text(title, style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(horizontal = 16.dp, vertical = 16.dp).semantics { heading() })
    if (isWorking) LinearProgressIndicator(Modifier.fillMaxWidth(), color = ArtyColors.Signal, trackColor = ArtyColors.Line)
    else HorizontalDivider(color = ArtyColors.Line)
}

@Composable
private fun BackToHome(onBack: () -> Unit) {
    ArtyTextButton("\u2039 ${SettingsPages.TITLE}", onClick = onBack, modifier = Modifier.semantics { contentDescription = "Back to ${SettingsPages.TITLE}" })
}

@Composable
private fun LoadProblem(message: String, onRetry: () -> Unit) {
    AlertLine(message)
    ArtyQuietButton(onClick = onRetry) { Text("Try again") }
}

@Composable
internal fun AlertLine(message: String, modifier: Modifier = Modifier) {
    Text(
        message, style = MaterialTheme.typography.bodyMedium, color = ArtyColors.Caution,
        modifier = modifier.padding(horizontal = 4.dp).semantics { liveRegion = LiveRegionMode.Assertive },
    )
}

@Composable
internal fun Folded(title: String, isOpen: Boolean, onToggle: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().clickable(role = Role.Button, onClick = onToggle)
                .semantics { stateDescription = if (isOpen) "Open" else "Closed" }.padding(horizontal = 4.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(title, style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            Icon(ArtyIcons.Chevron, contentDescription = null, tint = ArtyColors.TextFaint, modifier = Modifier.size(18.dp).rotate(if (isOpen) OPEN_CHEVRON_DEGREES else 0f))
        }
        if (isOpen) Column(Modifier.padding(start = 4.dp, bottom = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp), content = content)
    }
}

@Composable
private fun HomePage(settings: SettingsViewModel) {
    if (settings.needsKey) {
        KeyForm(SettingsPages.KEY_LABEL, SettingsPages.KEY_HELP, "Open settings", !settings.isLoading, settings.keyProblem, settings::typed, settings::useKey)
        return
    }
    val overview = settings.overview ?: return
    if (!overview.canChange) Notice(overview.whyNot)
    overview.groups.forEach { (id, label) -> ArtyQuietButton(onClick = { settings.openGroup(id, label) }, modifier = Modifier.fillMaxWidth()) { Text(label) } }
    ArtyQuietButton(onClick = settings::openTrust, modifier = Modifier.fillMaxWidth()) { Text(OnlineTrust.TITLE) }
    ArtyQuietButton(onClick = settings::openShelf, modifier = Modifier.fillMaxWidth()) { Text(EngineModels.TITLE) }
    ArtyQuietButton(onClick = { settings.openExtras() }, modifier = Modifier.fillMaxWidth()) { Text(ExtraRuntimes.TITLE) }
    ArtyQuietButton(onClick = settings::openEarlier, modifier = Modifier.fillMaxWidth()) { Text(SettingsPages.EARLIER) }
    ServerLists(overview)
}

@Composable
private fun ServerLists(overview: SettingsOverview) {
    FoldedList(SettingsPages.FLOORS, overview.safetyFloors)
    FoldedList(SettingsPages.FILE_ONLY, overview.fileOnly)
    FoldedList(SettingsPages.SERVICES, overview.services)
}

@Composable
internal fun FoldedList(title: String, lines: List<String>) {
    var isOpen by remember { mutableStateOf(false) }
    Folded(title, isOpen, { isOpen = !isOpen }) { lines.forEach { Notice(it) } }
}

@Composable
private fun KeyForm(label: String, help: String, button: String, enabled: Boolean, problem: String?, onTyping: () -> Unit, onKey: (String) -> Unit) {
    var typed by remember { mutableStateOf("") }
    if (help.isNotEmpty()) Notice(help)
    val type = { text: String ->
        typed = text
        onTyping()
    }
    TextLine(label, typed, type, isSecret = true, problem = problem)
    ArtyButton(
        onClick = {
            onKey(typed.trim())
            typed = ""
        },
        enabled = enabled && typed.isNotBlank(),
    ) { Text(button) }
}

@Composable
private fun GroupPage(view: SettingsGroup, settings: SettingsViewModel) {
    if (!view.canChange) Notice(view.whyNot)
    if (!view.engineAnswers) Notice(SettingsPages.NO_ENGINE)
    view.settings.forEach { setting -> settings.drafts[setting.name]?.let { SettingField(view, setting, it, settings) } }
    ArtyButton(onClick = settings::save, enabled = view.canChange && !settings.isSending) { Text("Save") }
    settings.placed.others.forEach { AlertLine(it) }
    StepAnswer(settings, SettingsViewModel.SAVE)
}

@Composable
internal fun StepAnswer(settings: SettingsViewModel, id: Long) {
    when (val step = settings.steps[id]) {
        is SettingsStep.AskYes -> AskFirst(step, !settings.isSending, settings::typed, { settings.sayYes(id, it) }, { settings.sayNo(id) })
        is SettingsStep.Elsewhere -> {
            AlertLine(step.message)
            ArtyQuietButton(onClick = settings::openAgain) { Text("Show the latest") }
        }
        is SettingsStep.Refused -> AlertLine(step.message)
        is SettingsStep.Problems, is SettingsStep.Done, is SettingsStep.Carried, null -> Unit
    }
}

@Composable
private fun AskFirst(asked: SettingsStep.AskYes, enabled: Boolean, onTyping: () -> Unit, onYes: (String) -> Unit, onNo: () -> Unit) {
    Card(ArtyColors.Caution, Modifier.broughtIntoView(asked)) {
        Text("Are you sure?", style = MaterialTheme.typography.titleMedium, modifier = Modifier.semantics { heading() })
        asked.sentences.forEach { AlertLine(it, Modifier.padding(vertical = 4.dp)) }
        KeyForm("Type Arty's own key to say yes", "", "Yes, do this", enabled, asked.keyProblem, onTyping, onYes)
        ArtyQuietButton(onClick = onNo) { Text("No, leave it") }
    }
}

@Composable
private fun EarlierPage(versions: List<SettingsVersion>, settings: SettingsViewModel) {
    if (versions.isEmpty()) Notice(SettingsPages.NO_CHANGES_YET)
    versions.forEach { version -> key(version.id) { VersionCard(version, settings) } }
}

@Composable
private fun VersionCard(version: SettingsVersion, settings: SettingsViewModel) {
    val on = time(version.time)
    Card(ArtyColors.TextDim) {
        Text("${version.groupLabel}, ${version.who}", style = MaterialTheme.typography.labelMedium, color = ArtyColors.TextDim)
        Text(on, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextDim)
        version.changes.forEach { Text(it.words, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 4.dp)) }
        ArtyQuietButton(
            onClick = { settings.undo(version.id) }, enabled = settings.overview?.canChange == true && !settings.isSending,
            modifier = Modifier.padding(top = 4.dp).semantics { contentDescription = "Undo the change of $on" },
        ) { Text("Undo") }
        StepAnswer(settings, version.id)
        (settings.steps[version.id] as? SettingsStep.Problems)?.let { UndoProblems(version, it.problems, settings) }
    }
}

@Composable
private fun UndoProblems(version: SettingsVersion, problems: Map<String, String>, settings: SettingsViewModel) {
    problems.values.forEach { AlertLine(it) }
    version.lostKey(problems)?.let { (item, name) ->
        KeyForm("Key of $name", "", "Undo with this key", !settings.isSending, null, settings::typed) { settings.undo(version.id, item to it) }
    }
}
