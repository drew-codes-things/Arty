package app.arty.core

import org.json.JSONObject

data class ExtraRuntime(private val parts: Map<String, Any?>) {
    val id = parts.text("id")
    val name = parts.text("name")
    val summary = parts.text("summary")
    val isInstalled = parts["installed"] == true
    val isGreyedOut = parts["greyed_out"] != false
    val canBeInstalled = parts["can_be_installed"] == true
    val startNote = parts.text("start_note")
    private val installNote = parts.text("install_note")
    private val whyNot = parts.text("why_not")
    val isNotReady = !isInstalled && !canBeInstalled && (!isGreyedOut || installNote.isNotEmpty())

    val needs: List<String> get() = parts.maps("requirements").map { line ->
        val state = ExtraRuntimes.stateWords(line.text("status"))
        "$state. Needs ${line.text("needs").ifEmpty { "something the engine doesn't name" }}. This machine: ${line.text("has").ifEmpty { "not told" }}"
    }

    val notes: List<String> get() {
        val notReady = if (isNotReady) installNote else null
        val refusal = "Can't be picked. ${ExtraRuntimes.inItsWords(whyNot).ifEmpty { ExtraRuntimes.NOT_ALL_MET }}"
        val others = setOf(if (isInstalled) "" else installNote, startNote).filter { it.isNotEmpty() && it != notReady }
        return listOfNotNull(
            refusal.takeIf { isGreyedOut && (whyNot.isEmpty() || whyNot != notReady) },
            notReady?.let { "${ExtraRuntimes.NOT_READY}. ${ExtraRuntimes.inItsWords(it)}".trim() },
        ) + others.map(ExtraRuntimes::inItsWords)
    }

    val facts: List<String> get() = listOf(
        said("Version ", parts.text("version")), sizeWords(), said("Licence: ", parts.text("licence")), parts.text("licence_notice"),
        said("Project: ", parts.text("official_project")), said("Reads: ", parts.texts("reads").joinToString(", ") { ".$it" }, " files"),
        said("Its maker doesn't state: ", parts.texts("not_stated").joinToString(", ")),
    ).filter { it.isNotEmpty() }

    private fun said(before: String, words: String, after: String = ""): String = if (words.isEmpty()) "" else "$before$words$after"

    private fun sizeWords(): String = when (val megabytes = parts["download_mb"]) {
        null -> ""
        0L -> "Download: less than 1 MB"
        else -> "Download: ${PlainJson.text(megabytes)} MB"
    }

    fun usedBy(labelOf: (String) -> String): String = said("Used by: ", parts.texts("models").joinToString(", ", transform = labelOf))

    fun wentBack(labelOf: (String) -> String): List<String> = parts.map("went_back").map { (model, why) ->
        "${labelOf(model)} went back to the normal runtime. ${ExtraRuntimes.inItsWords(PlainJson.text(why))}".trim()
    }
}

class ExtraRuntimes private constructor(private val parts: Map<String, Any?>) {
    val isSwitchedOn = parts["switched_on"] == true
    val readAt = (parts["read_at"] as? Number)?.toDouble()
    val models = parts.maps("models").map { it.text("name") to it.text("label") }
    val runtimes = parts.maps("runtimes").map(::ExtraRuntime)
    private val bestPick = parts.map("best_pick")
    private val installing = parts.map("installing")
    private val lastInstall = parts.map("last_install")
    val hasFailedInstall = installing.isEmpty() && lastInstall.isNotEmpty() && lastInstall["ok"] != true

    val installLine: String? get() = when {
        installing.isNotEmpty() -> "${installing.text("name")} is being installed. That can take long. Press Check again to see whether it is done."
        lastInstall.isEmpty() -> null
        hasFailedInstall -> "Installing ${lastInstall.text("name")} failed or broke off. ${lastInstall.text("message")}"
        else -> "${lastInstall.text("name")} was installed."
    }

    val switchLine: String? get() = if (isSwitchedOn) null else "$SWITCHED_OFF ${inItsWords(parts.text("switch_note"))}".trim()

    val bestLine: String? get() = when {
        runtimes.isEmpty() -> NONE_LISTED
        bestPick["id"] == null -> "$NO_BEST ${inItsWords(bestPick.text("why"))}".trim()
        else -> null
    }

    fun labelOf(model: String): String = models.find { it.first == model }?.second ?: model

    fun marks(runtime: ExtraRuntime): List<String> = listOfNotNull(
        BEST.takeIf { isBest(runtime) }, INSTALLED.takeIf { runtime.isInstalled }, NOT_READY.takeIf { runtime.isNotReady },
    )

    fun whyBest(runtime: ExtraRuntime): String = if (isBest(runtime)) inItsWords(bestPick.text("why")) else ""

    private fun isBest(runtime: ExtraRuntime): Boolean = bestPick["id"] == runtime.id

    fun canInstall(runtime: ExtraRuntime): Boolean =
        isSwitchedOn && !runtime.isInstalled && runtime.canBeInstalled && !runtime.isGreyedOut && installing.isEmpty()

    fun canUse(runtime: ExtraRuntime, model: String): Boolean =
        isSwitchedOn && runtime.isInstalled && !runtime.isGreyedOut && runtime.startNote.isEmpty() && models.any { it.first == model }

    companion object {
        const val TITLE = "Extra runtimes"
        const val ABOUT = "Programs of other projects that can run a model in place of the engine's normal runtime. Every model stays on the normal one until you choose otherwise. Names, requirements and reasons on this page come from the engine, not from Arty."
        const val NONE_LISTED = "The engine lists no extra runtimes."
        const val NO_BEST = "The engine marks none as the best pick for this machine, so the normal runtime stays the best choice."
        const val SWITCHED_OFF = "Installing and using extra runtimes is switched off. To turn it on, put \"extra_runtimes\": true in the engine's own engine.json and restart the engine."
        const val NOT_READY = "Not ready yet"
        const val NOT_ALL_MET = "Not every requirement is met for certain."
        const val NO_MODEL = "Pick a model"
        const val PICK_FIRST = "Pick a model above to use a runtime for it or to go back."
        private const val BEST = "Best pick"
        private const val INSTALLED = "Installed"
        private val STATES = mapOf("met" to "Met", "not met" to "Not met")

        fun fromJson(json: JSONObject) = ExtraRuntimes(PlainJson.readObject(json))

        fun stateWords(status: String): String = STATES[status] ?: "Not sure"

        fun inItsWords(text: String): String = if (text.isEmpty()) "" else "The engine says: \"$text\""

        fun runsOn(model: String, runtime: String): String = "$model runs on $runtime from its next start."
    }
}
