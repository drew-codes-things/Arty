package app.arty.core

data class ModelDraft(val uid: String, val model: String = "", val label: String = "", val inputPrice: String = "", val outputPrice: String = "")

data class ConnectionCard(
    val uid: String,
    val shortName: String,
    val saved: Map<String, Any?>?,
    val name: String,
    val address: String,
    val style: String,
    val models: List<ModelDraft>,
    val cap: String,
    val timeout: String,
    val limitField: String,
    val key: String = "",
    val headers: String = "",
) {
    val hasSavedKey: Boolean get() = saved?.get("has_key") == true
    val savedHeaders: List<String> get() = saved?.texts("header_names").orEmpty()

    override fun toString(): String = "ConnectionCard($shortName)"
}

object Connections {
    const val KEY_KEPT = "saved, leave empty to keep it"
    const val KEY_NEEDED = "the key this service gave you"
    const val NEEDS_SHORT_NAME = "Give this connection a short name first."
    const val TESTING = "Asking the service one short question..."
    private const val SAME_SHORT_NAME = "Another connection already has this short name."
    private const val DEFAULT_TIMEOUT_SECONDS = "60"
    private val STYLE_WORDS = mapOf("chat" to "Chat completions (most services)", "messages" to "Messages")

    fun styleWords(style: String): String = STYLE_WORDS[style] ?: style

    fun title(card: ConnectionCard): String = if (card.saved == null) "New connection" else "${card.saved.text("name")} (${card.shortName})"

    fun headersLabel(card: ConnectionCard): String {
        val kept = if (card.savedHeaders.isEmpty()) "" else " Saved: ${card.savedHeaders.joinToString(", ")}. Leave empty to keep them."
        return "Extra headers, one a line, such as X-Team: home.$kept"
    }

    fun newCard(view: SettingsGroup, uid: String): ConnectionCard = card(view, uid, "", null)

    fun savedCard(view: SettingsGroup, id: String, saved: Map<String, Any?>): ConnectionCard = card(view, "saved-$id", id, saved)

    private fun card(view: SettingsGroup, uid: String, id: String, saved: Map<String, Any?>?): ConnectionCard {
        val shown = saved.orEmpty()
        val models = shown.maps("models").mapIndexed { place, model ->
            ModelDraft("$uid-$place", model.text("model"), model.text("label"), model.text("input_price"), model.text("output_price"))
        }
        return ConnectionCard(
            uid, id, saved, shown.text("name"), shown.text("address"), shown.text("style").ifEmpty { view.styles.firstOrNull().orEmpty() },
            if (saved == null) listOf(ModelDraft("$uid-0")) else models, shown.text("monthly_cap"),
            shown.text("timeout_seconds").ifEmpty { DEFAULT_TIMEOUT_SECONDS },
            shown.text("reply_limit_field").ifEmpty { view.replyLimitFields.firstOrNull().orEmpty() },
        )
    }

    fun draft(card: ConnectionCard): Map<String, Any?> = typedIn(card) + secretsIn(card)

    fun read(card: ConnectionCard): Map<String, Any?> {
        val typed = draft(card)
        return if (card.saved != null && typed == shownOf(card, card.saved)) card.saved else typed
    }

    private fun shownOf(card: ConnectionCard, saved: Map<String, Any?>): Map<String, Any?> {
        val usual = SettingsGroup("", "", "", true, "", true, emptyList(), emptyList(), listOf(card.style), listOf(card.limitField), "")
        return typedIn(savedCard(usual, card.shortName, saved))
    }

    private fun typedIn(card: ConnectionCard): Map<String, Any?> = mapOf(
        "name" to card.name.trim(), "address" to card.address.trim(), "style" to card.style,
        "models" to card.models.map {
            mapOf(
                "model" to it.model.trim(), "label" to it.label.trim().ifEmpty { null },
                "input_price" to SettingsForm.numberOf(it.inputPrice), "output_price" to SettingsForm.numberOf(it.outputPrice),
            )
        },
        "monthly_cap" to SettingsForm.numberOf(card.cap), "timeout_seconds" to SettingsForm.numberOf(card.timeout), "reply_limit_field" to card.limitField,
    )

    private fun secretsIn(card: ConnectionCard): Map<String, Any?> = buildMap {
        card.key.trim().takeIf(String::isNotEmpty)?.let { put("key", it) }
        headersOf(card.headers).takeIf { it.isNotEmpty() }?.let { put("headers", it) }
    }

    private fun headersOf(text: String): Map<String, String> =
        SettingsForm.linesOf(text).associate { it.substringBefore(':').trim() to it.substringAfter(':', "").trim() }

    fun ownProblem(cards: List<ConnectionCard>): Pair<String, String>? {
        val names = cards.map { it.shortName.trim() }
        val wrong = cards.withIndex().firstOrNull { (place, _) -> names[place].isEmpty() || names.indexOf(names[place]) != place } ?: return null
        return wrong.value.uid to if (names[wrong.index].isEmpty()) NEEDS_SHORT_NAME else SAME_SHORT_NAME
    }
}
