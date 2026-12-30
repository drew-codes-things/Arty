package app.arty.ui

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.error
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import app.arty.SettingsViewModel
import app.arty.core.ConnectionsDraft
import app.arty.core.DevicesDraft
import app.arty.core.FieldDraft
import app.arty.core.PickDraft
import app.arty.core.SamplingDraft
import app.arty.core.ServerSetting
import app.arty.core.SettingsForm
import app.arty.core.SettingsGroup
import app.arty.core.SwitchDraft
import app.arty.core.TableDraft
import app.arty.core.TextDraft
import app.arty.core.TicksDraft

private const val LINES_SHOWN = 5

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun Modifier.broughtIntoView(reason: Any?): Modifier {
    val requester = remember { BringIntoViewRequester() }
    LaunchedEffect(reason) { if (reason != null) requester.bringIntoView() }
    return bringIntoViewRequester(requester)
}

@Composable
internal fun TextLine(
    label: String, value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier, hint: String = "", help: String = "",
    problem: String? = null, keyboard: KeyboardType = KeyboardType.Text, isSecret: Boolean = false, lines: Int = 1,
) {
    val said = listOfNotNull(help.ifEmpty { null }, problem)
    OutlinedTextField(
        value = value, onValueChange = onChange,
        label = { Text(label) },
        placeholder = if (hint.isEmpty()) null else ({ Text(hint) }),
        supportingText = if (said.isEmpty()) null else ({ said.forEachSaid(problem) }),
        isError = problem != null, singleLine = lines == 1, minLines = lines,
        shape = MaterialTheme.shapes.small, colors = artyFieldColors(),
        visualTransformation = shownAs(isSecret),
        keyboardOptions = KeyboardOptions(
            capitalization = KeyboardCapitalization.None, autoCorrectEnabled = false, keyboardType = if (isSecret) KeyboardType.Password else keyboard,
        ),
        modifier = modifier.fillMaxWidth().semantics { if (problem != null) error(problem) },
    )
}

internal fun shownAs(isSecret: Boolean): VisualTransformation = if (isSecret) PasswordVisualTransformation() else VisualTransformation.None

@Composable
private fun List<String>.forEachSaid(problem: String?) {
    Column { this@forEachSaid.forEach { if (it == problem) AlertLine(it) else Text(it, color = ArtyColors.TextDim) } }
}

@Composable
internal fun PickLine(label: String, options: List<Pair<String, String>>, picked: String, onPick: (String) -> Unit) {
    var isOpen by remember { mutableStateOf(false) }
    val shown = options.find { it.first == picked }?.second ?: picked
    Column(Modifier.fillMaxWidth()) {
        Text(label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.padding(horizontal = 4.dp))
        Box {
            ArtyOutlinedButton(onClick = { isOpen = true }, modifier = Modifier.fillMaxWidth().semantics { contentDescription = "$label: $shown" }) {
                Text(shown, modifier = Modifier.weight(1f))
            }
            DropdownMenu(expanded = isOpen, onDismissRequest = { isOpen = false }, shape = MaterialTheme.shapes.medium) {
                options.forEach { (name, words) ->
                    DropdownMenuItem(
                        text = { Text(words, color = if (name == picked) ArtyColors.SignalText else ArtyColors.Text) },
                        onClick = {
                            isOpen = false
                            onPick(name)
                        },
                        modifier = Modifier.semantics { selected = name == picked },
                    )
                }
            }
        }
    }
}

@Composable
internal fun SettingField(view: SettingsGroup, setting: ServerSetting, draft: FieldDraft, settings: SettingsViewModel) {
    val problem = settings.placed.fields[setting.name]
    val reason = settings.placed.takeIf { it.first == setting.name }
    val change = { next: FieldDraft -> settings.change(setting.name, next) }
    val isTyped = draft is TextDraft
    val showsItsHelp = isTyped || draft is DevicesDraft
    Column(Modifier.fillMaxWidth().broughtIntoView(reason), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        when (draft) {
            is SwitchDraft -> SwitchRow(setting.label, draft.isOn, { change(SwitchDraft(it)) }, enabled = !setting.isFixed)
            is TextDraft -> TypedField(setting, draft, problem, change)
            is PickDraft -> PickLine(setting.label, SettingsForm.options(view, setting), draft.name) { change(PickDraft(it)) }
            is TicksDraft -> TicksField(view, setting, draft, change)
            is TableDraft -> TableField(view, setting, draft, settings, change)
            is SamplingDraft -> SamplingField(view, setting, draft, settings, change)
            is ConnectionsDraft -> ConnectionsField(view, setting, draft, settings)
            is DevicesDraft -> HomeDevicesField(view.home, setting, draft, settings)
        }
        if (!showsItsHelp && setting.help.isNotEmpty()) Notice(setting.help)
        if (!isTyped) problem?.let { AlertLine(it) }
    }
}

@Composable
internal fun SettingTitle(label: String) {
    Text(label, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(start = 4.dp, top = 8.dp).semantics { heading() })
}

@Composable
private fun TypedField(setting: ServerSetting, draft: TextDraft, problem: String?, onChange: (FieldDraft) -> Unit) {
    val isNumber = setting.kind == SettingsForm.NUMBER
    TextLine(
        if (isNumber) SettingsForm.numberLabel(setting) else "${setting.label} (one a line)", draft.text, { onChange(TextDraft(it)) },
        help = setting.help, problem = problem, keyboard = if (isNumber) KeyboardType.Decimal else KeyboardType.Text, lines = if (isNumber) 1 else LINES_SHOWN,
    )
    val kept = SettingsForm.keptEntries(setting)
    if (kept.isNotEmpty()) Notice("Always on this list: ${kept.joinToString(", ")}.")
    if (setting.readings.isNotEmpty()) Notice("Arty reads these as: ${setting.readings.joinToString("; ")}.")
}

@Composable
private fun TicksField(view: SettingsGroup, setting: ServerSetting, draft: TicksDraft, onChange: (FieldDraft) -> Unit) {
    SettingTitle(setting.label)
    SettingsForm.options(view, setting).forEach { (name, words) ->
        SwitchRow(words, name in draft.names, { isOn -> onChange(TicksDraft(if (isOn) draft.names + name else draft.names - name)) })
    }
}

@Composable
private fun TableField(view: SettingsGroup, setting: ServerSetting, draft: TableDraft, settings: SettingsViewModel, onChange: (FieldDraft) -> Unit) {
    val isNumber = setting.kind == SettingsForm.MODEL_NUMBERS
    SettingTitle(setting.label)
    SettingsForm.items(view, setting).forEach { (name, words) ->
        val entry = "${setting.name}/$name"
        TextLine(
            words, draft.texts[name].orEmpty(), { onChange(TableDraft(draft.texts + (name to it))) },
            modifier = Modifier.broughtIntoView(settings.placed.takeIf { it.first == entry }), hint = if (isNumber) SettingsForm.USUAL else "",
            problem = settings.placed.entries[entry], keyboard = if (isNumber) KeyboardType.Decimal else KeyboardType.Text,
        )
    }
}

@Composable
private fun SamplingField(view: SettingsGroup, setting: ServerSetting, draft: SamplingDraft, settings: SettingsViewModel, onChange: (FieldDraft) -> Unit) {
    SettingTitle(setting.label)
    SettingsForm.items(view, setting).forEach { (name, words) ->
        val entry = "${setting.name}/$name"
        SamplingItem(setting, words, draft.texts[name].orEmpty(), settings.placed.entries[entry], settings.placed.takeIf { it.first == entry }) {
            onChange(SamplingDraft(draft.texts + (name to it)))
        }
    }
}

@Composable
private fun SamplingItem(
    setting: ServerSetting, title: String, texts: Map<String, String>, problem: String?, reason: Any?, onChange: (Map<String, String>) -> Unit,
) {
    var isOpen by remember { mutableStateOf(false) }
    LaunchedEffect(problem) { if (problem != null) isOpen = true }
    Column(Modifier.broughtIntoView(reason)) {
        Folded(title, isOpen, { isOpen = !isOpen }) {
            SettingsForm.samplingFields(setting).forEach { field ->
                TextLine(
                    SettingsForm.samplingLabel(field, setting), texts[field].orEmpty(), { onChange(texts + (field to it)) },
                    hint = SettingsForm.USUAL, keyboard = KeyboardType.Decimal,
                )
            }
            problem?.let { AlertLine(it) }
        }
    }
}
