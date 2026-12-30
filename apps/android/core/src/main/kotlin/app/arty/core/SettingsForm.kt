package app.arty.core

import org.json.JSONObject

data class EngineModel(val name: String, val label: String)

data class ServerSetting(
    val name: String,
    val label: String,
    val help: String,
    val kind: String,
    val value: Any?,
    val limits: Map<String, Any?>,
    val fixed: List<Any?>,
    val readings: List<String>,
) {
    val listed: List<String> get() = (value as? List<*>).orEmpty().map { it.toString() }
    val table: Map<String, Any?> get() = (value as? Map<*, *>).orEmpty().entries.associate { it.key.toString() to it.value }
    val isFixed: Boolean get() = fixed.isNotEmpty()
}

data class SettingsGroup(
    val id: String,
    val label: String,
    val revision: String,
    val canChange: Boolean,
    val whyNot: String,
    val engineAnswers: Boolean,
    val models: List<EngineModel>,
    val settings: List<ServerSetting>,
    val styles: List<String>,
    val replyLimitFields: List<String>,
    val warning: String,
    val home: HomeListing = HomeListing(),
) {
    companion object {
        fun fromJson(json: JSONObject): SettingsGroup {
            val plain = PlainJson.readObject(json)
            return SettingsGroup(
                plain.text("group"), plain.text("label"), plain.text("revision"), plain["can_change"] == true, plain.text("why_not"),
                plain["engine_answers"] != false,
                plain.maps("models").map { EngineModel(it.text("name"), it.text("label")) },
                plain.maps("settings").map(::settingFrom),
                plain.texts("styles"), plain.texts("reply_limit_fields"), plain.text("warning"), HomeListing.fromPlain(plain),
            )
        }

        private fun settingFrom(plain: Map<String, Any?>) = ServerSetting(
            plain.text("name"), plain.text("label"), plain.text("help"), plain.text("kind"), plain["value"], plain.map("limits"),
            (plain["fixed"] as? List<*>).orEmpty(), plain.texts("readings"),
        )
    }
}

internal fun Map<String, Any?>.text(name: String): String = PlainJson.text(this[name])

internal fun Map<String, Any?>.map(name: String): Map<String, Any?> =
    (this[name] as? Map<*, *>).orEmpty().entries.associate { it.key.toString() to it.value }

internal fun Map<String, Any?>.maps(name: String): List<Map<String, Any?>> =
    (this[name] as? List<*>).orEmpty().filterIsInstance<Map<*, *>>().map { found -> found.entries.associate { it.key.toString() to it.value } }

internal fun Map<String, Any?>.texts(name: String): List<String> = (this[name] as? List<*>).orEmpty().map(PlainJson::text)

sealed interface FieldDraft
data class SwitchDraft(val isOn: Boolean) : FieldDraft
data class TextDraft(val text: String) : FieldDraft
data class PickDraft(val name: String) : FieldDraft
data class TicksDraft(val names: Set<String>) : FieldDraft
data class TableDraft(val texts: Map<String, String>) : FieldDraft
data class SamplingDraft(val texts: Map<String, Map<String, String>>) : FieldDraft
data class ConnectionsDraft(val cards: List<ConnectionCard>) : FieldDraft

data class PlacedProblems(
    val fields: Map<String, String> = emptyMap(),
    val entries: Map<String, String> = emptyMap(),
    val others: List<String> = emptyList(),
    val first: String? = null,
)

object SettingsForm {
    const val SWITCH = "switch"
    const val NUMBER = "number"
    const val MODEL = "model"
    const val ONLINE_MODEL = "online_model"
    const val MODELS = "models"
    const val CHOICES = "choices"
    const val NAMES = "names"
    const val RULES = "rules"
    const val MODEL_LABELS = "model_labels"
    const val MODEL_NUMBERS = "model_numbers"
    const val MODEL_SAMPLING = "model_sampling"
    const val CONNECTIONS = "connections"
    const val HOME_DEVICES = "home_devices"
    const val USUAL = "usual"
    private const val NOT_PICKED = "Nothing picked"
    private const val ONLINE_PREFIX = "remote/online/"
    private const val PROVIDERS = "providers"
    private val FIELD_WORDS = mapOf(
        "temperature" to "Variety (temperature)", "top_k" to "Words to pick from (top_k)", "top_p" to "Likely words only (top_p)",
        "min_p" to "Least likely word (min_p)", "presence_penalty" to "New subjects (presence_penalty)",
    )

    fun drafts(view: SettingsGroup): Map<String, FieldDraft> =
        view.settings.mapNotNull { setting -> draftOf(view, setting)?.let { setting.name to it } }.toMap()

    private fun draftOf(view: SettingsGroup, setting: ServerSetting): FieldDraft? = when (setting.kind) {
        SWITCH -> SwitchDraft(setting.value == true)
        NUMBER -> TextDraft(PlainJson.text(setting.value))
        MODEL, ONLINE_MODEL -> PickDraft(PlainJson.text(setting.value))
        MODELS, CHOICES -> TicksDraft(setting.listed.toSet())
        NAMES, RULES -> TextDraft((setting.listed - keptEntries(setting).toSet()).joinToString("\n"))
        MODEL_LABELS, MODEL_NUMBERS -> TableDraft(items(view, setting).associate { (name, _) -> name to PlainJson.text(setting.table[name]) })
        MODEL_SAMPLING -> SamplingDraft(items(view, setting).associate { (name, _) -> name to samplingTexts(setting, name) })
        CONNECTIONS -> ConnectionsDraft(setting.table.keys.map { Connections.savedCard(view, it, setting.table.map(it)) })
        HOME_DEVICES -> DevicesDraft(setting.table.mapValues { PlainJson.text(it.value) })
        else -> null
    }

    private fun samplingTexts(setting: ServerSetting, model: String): Map<String, String> {
        val saved = setting.table.map(model)
        return samplingFields(setting).associateWith { saved.text(it) }
    }

    fun samplingFields(setting: ServerSetting): List<String> = setting.limits.map("fields").keys.toList()

    fun samplingLabel(field: String, setting: ServerSetting): String {
        val (low, high) = setting.limits.map("fields").texts(field)
        return "${FIELD_WORDS[field] ?: field}, $low to $high"
    }

    fun numberLabel(setting: ServerSetting): String {
        val unit = setting.limits.text("unit")
        return "${setting.label} (${setting.limits.text("low")} to ${setting.limits.text("high")}${if (unit.isEmpty()) "" else " $unit"})"
    }

    fun keptEntries(setting: ServerSetting): List<String> = setting.listed.filter { it in setting.fixed }

    fun options(view: SettingsGroup, setting: ServerSetting): List<Pair<String, String>> = when (setting.kind) {
        MODEL -> notPicked(setting) + named(view.models, listOf(PlainJson.text(setting.value)))
        ONLINE_MODEL -> onlineOptions(view, PlainJson.text(setting.value))
        CHOICES -> setting.limits.texts("choices").map { it to it }
        else -> named(view.models, setting.listed)
    }

    private fun notPicked(setting: ServerSetting) = if (setting.limits["required"] == true) emptyList() else listOf("" to NOT_PICKED)

    private fun named(models: List<EngineModel>, extra: Collection<String>): List<Pair<String, String>> {
        val known = models.map { it.name to if (it.label.isNotEmpty() && it.label != it.name) "${it.label} (${it.name})" else it.name }
        return known + extra.filter { name -> name.isNotEmpty() && models.none { it.name == name } }.map { it to it }
    }

    private fun onlineOptions(view: SettingsGroup, picked: String): List<Pair<String, String>> {
        val providers = view.settings.find { it.name == PROVIDERS }?.table.orEmpty()
        val listed = providers.keys.flatMap { id ->
            val provider = providers.map(id)
            provider.maps("models").map { "$ONLINE_PREFIX$id/${it.text("model")}" to "${it.text("label").ifEmpty { it.text("model") }} (${provider.text("name")})" }
        }
        val isGone = picked.isNotEmpty() && listed.none { it.first == picked }
        return listOf("" to NOT_PICKED) + listed + if (isGone) listOf(picked to picked) else emptyList()
    }

    fun items(view: SettingsGroup, setting: ServerSetting): List<Pair<String, String>> = named(view.models, setting.table.keys)

    fun linesOf(text: String): List<String> = text.lines().map(String::trim).filter(String::isNotEmpty)

    fun numberOf(text: String): Any? {
        val typed = text.trim().ifEmpty { return null }
        val found = typed.replaceFirst(',', '.').toBigDecimalOrNull()?.toDouble()
        return if (found != null && found.isFinite()) PlainJson.number(found) else typed
    }

    fun changedValues(view: SettingsGroup, drafts: Map<String, FieldDraft>): Map<String, Any?> {
        val start = drafts(view)
        return view.settings.filter { it.name in start }
            .associate { it.name to read(view, it, drafts[it.name] ?: start.getValue(it.name)) }
            .filter { (name, value) -> value != read(view, view.settings.first { it.name == name }, start.getValue(name)) }
    }

    private fun read(view: SettingsGroup, setting: ServerSetting, draft: FieldDraft): Any? = when (draft) {
        is SwitchDraft -> draft.isOn
        is TextDraft -> if (setting.kind == NUMBER) numberOf(draft.text) else keptEntries(setting).let { kept -> kept + (linesOf(draft.text) - kept.toSet()) }
        is PickDraft -> draft.name
        is TicksDraft -> (setting.listed + options(view, setting).map { it.first }).distinct().filter { it in draft.names }
        is TableDraft -> withoutEmpty(view, setting) { name -> readEntry(setting, draft.texts[name].orEmpty()) }
        is SamplingDraft -> withoutEmpty(view, setting) { name -> readSampling(setting, name, draft.texts[name].orEmpty()) }
        is ConnectionsDraft -> draft.cards.associate { it.shortName.trim() to Connections.read(it) }
        is DevicesDraft -> draft.ticks
    }

    private fun withoutEmpty(view: SettingsGroup, setting: ServerSetting, valueOf: (String) -> Any?): Map<String, Any> =
        items(view, setting).mapNotNull { (name, _) -> valueOf(name)?.let { name to it } }.toMap()

    private fun readEntry(setting: ServerSetting, text: String): Any? = if (setting.kind == MODEL_LABELS) text.trim().ifEmpty { null } else numberOf(text)

    private fun readSampling(setting: ServerSetting, model: String, texts: Map<String, String>): Map<String, Any?>? {
        val fields = samplingFields(setting)
        val typed = fields.mapNotNull { field -> numberOf(texts[field].orEmpty())?.let { field to it } }.toMap()
        return (typed + setting.table.map(model).filterKeys { it !in fields }).ifEmpty { null }
    }

    fun place(view: SettingsGroup, drafts: Map<String, FieldDraft>, problems: Map<String, String>): PlacedProblems =
        problems.entries.fold(PlacedProblems()) { placed, (key, message) ->
            val setting = view.settings.find { it.name in drafts && (key == it.name || key.startsWith("${it.name}/")) }
                ?: return@fold placed.copy(others = placed.others + message)
            val entry = key.removePrefix(setting.name).removePrefix("/")
            if (entry.isNotEmpty() && entry in entriesOf(view, setting, drafts.getValue(setting.name))) {
                return@fold placed.copy(entries = placed.entries + (key to message), first = placed.first ?: key)
            }
            val said = if (entry.isEmpty()) message else "$entry: $message"
            placed.copy(fields = placed.fields + (setting.name to said), first = placed.first ?: setting.name)
        }

    private fun entriesOf(view: SettingsGroup, setting: ServerSetting, draft: FieldDraft): List<String> = when (draft) {
        is TableDraft, is SamplingDraft -> items(view, setting).map { it.first }
        is ConnectionsDraft -> draft.cards.map { it.shortName.trim() }
        is DevicesDraft -> view.home.devices.map { it.id }
        else -> emptyList()
    }
}
