package app.arty.core

import org.json.JSONObject
import java.util.Locale

data class ModelDownload(val name: String, val total: Long, val completed: Long) {
    val words: String get() {
        if (total <= 0) return "$name is being downloaded. The engine hasn't told a size yet."
        return "$name is being downloaded: ${EngineModels.roomWords(completed)} of ${EngineModels.sizeWords(total)}, ${completed * WHOLE / total}%."
    }

    internal companion object {
        private const val WHOLE = 100

        fun runningIn(answer: Map<String, Any?>): ModelDownload? =
            answer.map("downloading").takeIf { it.isNotEmpty() }?.let { ModelDownload(it.text("name"), it.bytes("total"), it.bytes("completed")) }
    }
}

data class CardChoice(val card: String, val words: String, val isNow: Boolean) {
    internal companion object {
        fun readFrom(parts: Map<String, Any?>): CardChoice? {
            val card = (parts["card"] as? String)?.ifBlank { null } ?: return null
            val words = (parts["words"] as? String)?.ifBlank { null } ?: return null
            return CardChoice(card, words, parts["is_now"] == true)
        }
    }
}

data class ShelfModel(private val parts: Map<String, Any?>) {
    val name = parts.text("name")
    val label = parts.text("label").ifEmpty { name }
    val isInUse = parts.text("in_use").isNotEmpty()
    val cardChoices = parts.map("card").maps("choices").mapNotNull(CardChoice::readFrom)

    fun lines(cardBytes: Long, hasSeveralCards: Boolean): List<String> = listOf(
        if (label == name) "" else name, "On disk: ${EngineModels.sizeWords(parts.bytes("bytes"))}", fitWords(cardBytes),
        if (isInUse) "In use: ${parts.text("in_use")}" else "",
    ).filter { it.isNotEmpty() } + if (hasSeveralCards || cardChoices.isNotEmpty()) cardUse(parts.map("card")) else emptyList()

    private fun fitWords(cardBytes: Long): String {
        val fits = parts["fits"] as? Boolean ?: return ""
        val memory = "the ${EngineModels.sizeWords(cardBytes)} of graphics memory set for models"
        return if (fits) "Fits $memory" else "Doesn't fit $memory, so it runs partly on the processor and is slow"
    }

    private fun cardUse(use: Map<String, Any?>): List<String> {
        if (use.isEmpty()) return emptyList()
        val suggested = use.text("suggested")
        val suggestion = if (suggested.isEmpty() || suggested == use.text("now")) "" else "The engine suggests: $suggested"
        val inItsWords = listOf(use.text("why"), use.text("note")).map(ExtraRuntimes::inItsWords)
        return (listOf("Graphics card: ${use.text("now")}") + cardState(use) + suggestion + inItsWords).filter { it.isNotEmpty() }
    }

    private fun cardState(use: Map<String, Any?>): List<String> {
        val setBy = use.text("set_by").ifEmpty { return emptyList() }
        val fits = when (use["fits"]) {
            true -> "Fits there when nothing else is loaded"
            false -> "Doesn't fit there"
            else -> "Not known whether it fits there"
        }
        val reason = use.text("fits_why")
        return listOf("Set by: $setBy", if (reason.isEmpty()) fits else "$fits: $reason", if (use["waits"] == true) CARD_WAITS else "")
    }

    private companion object {
        const val CARD_WAITS = "It is loaded on another card now and moves the next time it is loaded."
    }
}

data class ShelfOffer(private val parts: Map<String, Any?>) {
    val name = parts.text("name")
    private val bytes = parts.bytes("bytes")
    private val fit = FITS[parts.text("fits")]

    val lines: List<String> get() = listOf(
        "Download: ${if (bytes > 0 && parts["is_estimated"] == true) "about " else ""}${EngineModels.sizeWords(bytes)}",
        fit ?: "Not known whether it fits", ExtraRuntimes.inItsWords(parts.text("why")),
    ).filter { it.isNotEmpty() }

    val whyNot: String = parts.text("why_not").ifEmpty { if (bytes > 0 && fit != null) "" else EngineModels.SIZE_NOT_KNOWN }

    private companion object {
        val FITS = mapOf("fits" to "Fits this machine", "partly" to "Fits partly: the rest runs from ordinary memory")
    }
}

class EngineModels private constructor(private val parts: Map<String, Any?>) {
    private val cards = parts.maps("cards")
    private val last = parts.map("last_download")
    val canChange = parts["can_change"] == true
    val models = parts.maps("models").map(::ShelfModel)
    val offers = (parts.maps("offers") + listOf(parts.map("offer")).filter { it.isNotEmpty() }).map(::ShelfOffer)
    val leftOut = parts.maps("left_out").map { "${it.text("name")}: ${it.text("why").ifEmpty { "the engine gave no reason" }}" }
    val limits = parts.texts("limits")
    val downloading = ModelDownload.runningIn(parts)
    val hasFailedDownload = last.isNotEmpty() && last["ok"] != true && last["cancelled"] != true

    val notices: List<String> get() = listOf(ABOUT, if (canChange) "" else parts.text("why_not")).filter { it.isNotEmpty() }

    val lastLine: String? get() = when {
        last.isEmpty() -> null
        last["ok"] == true -> "${last.text("name")} was downloaded. You can pick it under Models."
        else -> "${last.text("name")} was not downloaded. ${last.text("message")}".trim()
    }

    val offerNotices: List<String> get() {
        val room = (parts["free_bytes"] as? Number)?.let { "Free on the engine's disk: ${roomWords(it.toLong())}" } ?: DISK_NOT_SEEN
        return listOf(parts.text("offer_note")).filter { it.isNotEmpty() } + if (offers.isEmpty()) emptyList() else listOf(room, BEST_FIRST)
    }

    val cardLines: List<String> get() {
        if (!hasSeveralCards) return emptyList()
        val each = cards.mapIndexed { place, card ->
            val id = card.text("id")
            "Card ${place + 1}: ${card.text("name")}, ${cardMemory(card)}. ${if (id.isEmpty()) "It has no id, so it can't be chosen." else "Id: $id"}"
        }
        return each + listOf(parts.text("cards_note"), parts.text("cards_how"), noCardChoice).filter { it.isNotEmpty() }
    }

    val cardNotice: String get() = if (cards.isEmpty()) noCardChoice else ""

    private val noCardChoice get() = if (models.any { it.cardChoices.isNotEmpty() }) "" else parts.text("no_card_choice")

    private val hasSeveralCards get() = cards.size > 1

    fun lines(model: ShelfModel): List<String> = model.lines(parts.bytes("card_bytes"), hasSeveralCards)

    fun canRemove(model: ShelfModel): Boolean = canChange && !model.isInUse && parts["only_lists"] != true

    private fun cardMemory(card: Map<String, Any?>): String {
        if (card.bytes("bytes") <= 0) return "memory not known"
        val free = (card["free_bytes"] as? Number)?.toLong() ?: return "${sizeWords(card.bytes("bytes"))}, free memory not known"
        return "${sizeWords(card.bytes("bytes"))}, ${roomWords(free)} free"
    }

    companion object {
        const val TITLE = "Download and remove models"
        const val ABOUT = "The models on your engine's disk. A model in use can't be removed."
        const val ON_DISK = "On the engine's disk"
        const val TO_DOWNLOAD = "Models to download"
        const val CARDS = "Graphics cards"
        const val LEFT_OUT = "Left out by the engine"
        const val LIMITS = "What isn't possible here yet"
        const val NONE_HERE = "The engine has no model yet."
        const val DISK_NOT_SEEN = "Arty can't see how much room the engine's disk has. Check that before you download."
        const val BEST_FIRST = "Best for this machine first."
        const val SIZE_NOT_KNOWN = "The engine can't tell its size, so Arty can't check whether it fits and doesn't download it."
        const val LOST = "Arty can't be reached right now. The download may still go on. Trying again."
        const val TOO_OLD = "Your Arty can't show the engine's models yet. Update Arty's brain."
        const val REMOVED = "Removed."
        const val MAY_HAVE_WORKED = "Arty's answer got lost, so it may have worked or still be going on: check the list on this page."
        const val NOT_SENT = "That wasn't sent, so nothing changed."
        const val PICK_A_CARD = "Set the graphics card to:"
        const val CARD_CHANGED = "Changed. You can undo it under Earlier changes."
        const val LOOK_AGAIN_MS = 2_000L
        private const val NO_BYTES = "0 MB"
        private const val GB = 1e9
        private const val MB = 1_000_000L

        fun fromJson(json: JSONObject) = EngineModels(PlainJson.readObject(json))

        fun sizeWords(bytes: Long): String = when {
            bytes <= 0 -> "size not known"
            bytes >= GB -> String.format(Locale.ROOT, "%.1f GB", bytes / GB)
            bytes >= MB -> "${(bytes + MB / 2) / MB} MB"
            else -> "less than 1 MB"
        }

        internal fun roomWords(bytes: Long): String = if (bytes > 0) sizeWords(bytes) else NO_BYTES
    }
}

private fun Map<String, Any?>.bytes(name: String): Long = (this[name] as? Number)?.toLong() ?: 0
