package app.arty.core

import org.json.JSONObject

data class OnlineModel(val provider: String, val providerName: String, val model: String, val label: String, val isTrusted: Boolean)

object OnlineTrust {
    const val TITLE = "Trusted online models"
    const val ABOUT = "A trusted model works with the same tools, memory and Allow cards as the home model. Before you switch one on, this page shows what it may then see. Switching off is one tap and works at once."
    const val NONE_ADDED = "No online model was added yet. Add one under Connections."
    const val TRUSTED = "Trusted."
    const val NOT_TRUSTED = "Not trusted any more."

    fun changed(isTrusted: Boolean): String = if (isTrusted) TRUSTED else NOT_TRUSTED

    fun modelsIn(json: JSONObject): List<OnlineModel> = PlainJson.readObject(json).maps("providers").flatMap { provider ->
        provider.maps("models").map { model ->
            val name = model.text("model")
            OnlineModel(provider.text("id"), provider.text("name"), name, model.text("label").ifEmpty { name }, model["trusted"] == true)
        }
    }
}
