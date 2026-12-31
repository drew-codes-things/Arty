package app.arty.core

import org.json.JSONException
import org.json.JSONObject

data class SettingsOverview(
    val groups: List<Pair<String, String>>,
    val canChange: Boolean,
    val whyNot: String,
    val safetyFloors: List<String>,
    val fileOnly: List<String>,
    val services: List<String>,
) {
    companion object {
        fun fromJson(json: JSONObject): SettingsOverview {
            val plain = PlainJson.readObject(json)
            return SettingsOverview(
                plain.maps("groups").map { it.text("id") to it.text("label") }, plain["can_change"] == true, plain.text("why_not"), plain.texts("safety_floors"),
                plain.maps("file_only").map { "${it.text("label")} (${it.text("name")})${if (it["needs_restart"] == true) ", needs a restart" else ""}" },
                plain.maps("services").map { "${it.text("label")}: ${if (it["is_set"] == true) "set" else SettingsPages.NOT_SET}" },
            )
        }
    }
}

data class SettingsYes(val sentences: List<String>, val ownerKey: String, val agree: String? = null) {
    override fun toString(): String = "SettingsYes(${sentences.size} sentences)"
}

data class SettingsChange(private val parts: Map<String, Any?>) {
    private val item = parts.text("item")
    private val before = parts["before"]
    private val after = parts["after"]

    val words: String get() {
        val about = if (item.isEmpty()) parts.text("label") else "${parts.text("label")}, $item"
        return "$about: ${whatChanged()}"
    }

    private fun whatChanged(): String = when {
        parts["new_key"] == true -> "new key"
        "added" in parts -> listOfNotNull(namesFor("added", "added"), namesFor("took out", "removed")).joinToString("; ")
        item.isNotEmpty() && after == null -> "took out ${SettingsPages.valueWords(before)}"
        item.isNotEmpty() && before == null -> "added ${SettingsPages.valueWords(after)}"
        else -> fromTo(SettingsPages.valueWords(before), SettingsPages.valueWords(after))
    }

    private fun namesFor(verb: String, part: String): String? = parts.texts(part).takeIf { it.isNotEmpty() }?.let { "$verb ${it.joinToString(", ")}" }

    private fun fromTo(was: String, now: String): String = if (was == now) "changed" else "$was \u2192 $now"

    internal fun lostConnection(): Pair<String, String>? = parts.map("before").takeIf { it["has_key"] == true }?.let { item to it.text("name") }
}

data class SettingsVersion(val id: Long, val time: Double, val who: String, val groupLabel: String, val changes: List<SettingsChange>) {
    fun lostKey(problems: Map<String, String>): Pair<String, String>? =
        changes.firstNotNullOfOrNull { change -> change.lostConnection()?.takeIf { (item, _) -> "providers/$item" in problems } }

    companion object {
        fun fromJson(json: JSONObject) = SettingsVersion(
            json.getLong("id"), json.optDouble("time", 0.0), json.optString("who"), json.optString("group_label"),
            PlainJson.readObject(json).maps("changes").map(::SettingsChange),
        )
    }
}

sealed interface SettingsStep {
    data class Done(val group: SettingsGroup) : SettingsStep
    data class Problems(val problems: Map<String, String>) : SettingsStep
    data class Carried(val words: String?) : SettingsStep
    data class AskYes(val sentences: List<String>, val keyProblem: String? = null, val agree: String? = null) : SettingsStep
    data class Elsewhere(val message: String) : SettingsStep
    data class Refused(val message: String) : SettingsStep
}

object SettingsPages {
    const val TITLE = "Arty's settings"
    const val EARLIER = "Earlier changes"
    const val LOADING = "Loading..."
    const val KEY_LABEL = "Arty's own key"
    const val KEY_HELP = "This needs Arty's own key, the one set on its server. It is used while this page is open and not kept on this phone."
    const val UNTOUCHED_MS = 2 * 60 * 1000L
    const val DROPPED_WHILE_AWAY = "You left Arty for a moment, so a key you typed here and everything you hadn't saved are gone."
    const val DROPPED_UNTOUCHED = "Nothing was touched for two minutes, so a key you typed here and everything you hadn't saved are gone."
    const val WAS_BEING_SENT = "A change was just being sent. Earlier changes shows whether it was saved."
    const val WAS_BEING_SENT_THERE = "A change was just being sent. Open its page again to see whether it went through."
    const val NEEDS_YES_THERE = "The change on the page you left needs your yes, so it wasn't made. Open its page again to make it."
    private const val ON_THE_PAGE_YOU_LEFT = "About the change on the page you left:"
    private const val NOT_MADE_THERE = "It wasn't made. Open its page again to make it."
    const val UNKNOWN_KEY = "Arty's server doesn't know this key, so it wasn't sent."
    const val SAVED = "Saved. You can undo it under Earlier changes."
    const val UNDONE = "Undone."
    const val NOTHING_CHANGED = "Nothing was changed."
    const val NO_ENGINE = "Arty's engine isn't answering, so only the models already picked are shown."
    const val NO_CHANGES_YET = "Nothing was changed yet."
    const val FLOORS = "What no page can switch off"
    const val FILE_ONLY = "Settings only Arty's server can change"
    const val SERVICES = "Services set on Arty's server"
    const val NOT_SET = "not set"
    private const val EMPTY = "nothing"
    private const val LONGEST_VALUE = 160
    private const val FORBIDDEN = 403
    private const val NEEDS_YES = "needs_yes"
    private const val NEEDS_KEY = "needs_key"
    private const val NEEDS_APPROVAL = "needs_approval"
    private const val CHANGED_ELSEWHERE = "changed_elsewhere"

    fun needsOwnKey(error: ArtyException): Boolean = error.status == FORBIDDEN && error.fromBrain && !error.accessLapsed

    fun keyProblem(error: ArtyException): String =
        if (error.status == ArtyClient.IDENTITY_NOT_PROVEN) UNKNOWN_KEY else error.message ?: Problem.GENERIC

    fun attempt(yes: SettingsYes?, send: (SettingsYes?) -> SettingsStep): SettingsStep = try {
        send(yes)
    } catch (error: ArtyException) {
        stepAfter(error, yes)
    }

    private fun stepAfter(error: ArtyException, yes: SettingsYes?): SettingsStep {
        val answer = answerIn(error)
        val message = error.message ?: Problem.GENERIC
        return when {
            "problems" in answer -> SettingsStep.Problems(answer.map("problems").mapValues { PlainJson.text(it.value) })
            answer["type"] == NEEDS_YES -> SettingsStep.AskYes(sentencesIn(answer))
            answer.map("error")["type"] == NEEDS_APPROVAL -> SettingsStep.AskYes(listOf(message), agree = answer.map("error").text("agree"))
            answer["type"] == NEEDS_KEY && yes != null -> SettingsStep.AskYes(yes.sentences, message, yes.agree)
            answer["type"] == CHANGED_ELSEWHERE -> SettingsStep.Elsewhere(message)
            else -> SettingsStep.Refused(message)
        }
    }

    fun afterLeaving(step: SettingsStep): String? = when (step) {
        is SettingsStep.Done, is SettingsStep.Carried -> null
        is SettingsStep.AskYes -> step.keyProblem?.let { "$ON_THE_PAGE_YOU_LEFT $it $NOT_MADE_THERE" } ?: NEEDS_YES_THERE
        is SettingsStep.Problems -> "$ON_THE_PAGE_YOU_LEFT ${step.problems.values.joinToString(" ")}"
        is SettingsStep.Elsewhere -> "$ON_THE_PAGE_YOU_LEFT ${step.message}"
        is SettingsStep.Refused -> "$ON_THE_PAGE_YOU_LEFT ${step.message}"
    }

    fun questionsIn(error: ArtyException): List<String> = answerIn(error).let { if (it["type"] == NEEDS_YES) sentencesIn(it) else emptyList() }

    private fun sentencesIn(answer: Map<String, Any?>): List<String> = answer.maps("asks").map { it.text("sentence") }

    private fun answerIn(error: ArtyException): Map<String, Any?> = try {
        PlainJson.readObject(JSONObject(error.body))
    } catch (_: JSONException) {
        emptyMap()
    }

    fun valueWords(value: Any?): String = when (value) {
        null -> NOT_SET
        "", emptyList<Any?>() -> EMPTY
        is Boolean -> if (value) "on" else "off"
        is List<*> -> shortened(value.joinToString(", ") { PlainJson.text(it) })
        is Map<*, *> -> shortened(value["name"]?.toString() ?: PlainJson.write(value).toString())
        else -> PlainJson.text(value)
    }

    private fun shortened(words: String): String = if (words.length > LONGEST_VALUE) "${words.take(LONGEST_VALUE)}..." else words
}
