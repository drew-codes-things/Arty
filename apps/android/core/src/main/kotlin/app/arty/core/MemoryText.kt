package app.arty.core

import org.json.JSONException
import org.json.JSONObject

data class MemoryTextDoc(val text: String, val version: String)

data class MemoryVersion(
    val id: Int,
    val time: Double,
    val source: String,
    val added: Int,
    val removed: Int,
    val facts: Int,
    val rolledBackTo: Int?,
)

data class MemoryLineProblem(val line: Int, val problem: String)

sealed interface MemoryTextSave {
    data class Saved(
        val doc: MemoryTextDoc,
        val changed: Boolean,
        val added: Int,
        val removed: Int,
        val savedVersion: Int?,
        val warning: String?,
        val evidenceChanged: Int = 0,
    ) : MemoryTextSave

    data class Stale(val message: String, val latest: MemoryTextDoc) : MemoryTextSave

    data class Refused(val message: String, val lines: List<MemoryLineProblem>) : MemoryTextSave

    data class ConfirmLargeDelete(val removing: Int) : MemoryTextSave
}

data class MemoryTextResend(val text: String, val confirmed: Boolean)

object MemoryText {
    private const val HTTP_BAD_REQUEST = 400
    private const val HTTP_CONFLICT = 409
    private const val ROLLBACK = "rollback"
    private const val UNKNOWN_SOURCE = "Changed"
    private val SOURCES = mapOf(
        "chat" to "Learned in a chat",
        "tool" to "Arty's memory tool",
        "app" to "Memory page",
        "text" to "Edited as text",
        "forget" to "Forgotten",
        "tidy" to "Nightly tidy-up",
        "restore" to "Tidy-up undone",
        "found" to "As Arty found it",
    )

    fun confirmedSave(counted: String, current: String) =
        if (counted == current) MemoryTextResend(counted, confirmed = true) else MemoryTextResend(current, confirmed = false)

    fun summary(version: MemoryVersion): String {
        val who = if (version.source == ROLLBACK) "Rolled back to #${version.rolledBackTo}" else SOURCES[version.source] ?: UNKNOWN_SOURCE
        return "#${version.id} $who: ${version.added} added, ${version.removed} removed, ${version.facts} facts"
    }

    fun outcome(save: MemoryTextSave): String = when (save) {
        is MemoryTextSave.Saved -> MemoryWarning.shown(savedMessage(save), save.warning)
        is MemoryTextSave.Stale -> save.message
        is MemoryTextSave.Refused -> save.lines.joinToString("\n") { "Line ${it.line}: ${it.problem}" }
        is MemoryTextSave.ConfirmLargeDelete ->
            "Remove ${save.removing} ${if (save.removing == 1) "fact" else "facts"}? You can roll this back from History."
    }

    private fun sureness(changed: Int) =
        if (changed > 0) "Updated how sure Arty is about $changed ${if (changed == 1) "fact" else "facts"}." else ""

    private fun savedMessage(save: MemoryTextSave.Saved): String {
        val sure = sureness(save.evidenceChanged)
        if (!save.changed) return sure.ifEmpty { "No changes to save." }
        val saved = "Saved as #${save.savedVersion}: ${save.added} added, ${save.removed} removed."
        return if (sure.isEmpty()) saved else "$saved $sure"
    }

    internal fun doc(json: JSONObject) = MemoryTextDoc(json.optString("text"), json.optString("version"))

    internal fun saved(json: JSONObject) = MemoryTextSave.Saved(
        doc(json),
        json.optBoolean("changed"),
        json.optInt("added"),
        json.optInt("removed"),
        (json.opt("saved_version") as? Number)?.toInt(),
        MemoryWarning.from(json),
        json.optInt("evidence_changed"),
    )

    internal fun version(json: JSONObject) = MemoryVersion(
        json.optInt("id"),
        json.optDouble("time", 0.0),
        json.optString("source"),
        json.optInt("added"),
        json.optInt("removed"),
        json.optInt("facts"),
        (json.opt("rolled_back_to") as? Number)?.toInt(),
    )

    internal fun refusal(error: ArtyException): MemoryTextSave? {
        val body = try {
            JSONObject(error.body)
        } catch (failure: JSONException) {
            return null
        }
        val removing = body.opt("confirm_large_delete")
        if (error.status == HTTP_CONFLICT && removing is Int) return MemoryTextSave.ConfirmLargeDelete(removing)
        if (error.status == HTTP_CONFLICT && body.opt("text") is String) return MemoryTextSave.Stale(error.message.orEmpty(), doc(body))
        val lines = body.optJSONObject("error")?.optJSONArray("lines") ?: return null
        if (error.status != HTTP_BAD_REQUEST) return null
        val problems = (0 until lines.length()).mapNotNull { lines.optJSONObject(it) }.map { MemoryLineProblem(it.optInt("line"), it.optString("problem")) }
        return MemoryTextSave.Refused(error.message.orEmpty(), problems)
    }
}
