package app.arty.data

import app.arty.core.Attachment
import app.arty.core.Delivery
import app.arty.core.MainModel
import app.arty.core.ReplySteps
import app.arty.core.Timeline
import app.arty.core.TurnReport
import app.arty.core.TurnStatus
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

data class StoredMessage(
    val role: String,
    val content: String,
    val time: Long,
    val tools: List<String> = emptyList(),
    val failed: Boolean = false,
    val attachments: List<Attachment> = emptyList(),
    /** A call or text Arty set up for the phone to open (PhoneAction JSON), shown as a button under the reply. */
    val phoneAction: String? = null,
    val report: TurnReport? = null,
    val rating: String? = null,
    val ratingId: Long? = null,
    val noRating: Boolean = false,
    val ratedText: String? = null,
    val turnId: String? = null,
    val delivery: Delivery? = null,
    val attempts: Int = 0,
    val retryAt: Long = 0L,
    val mayBeTaken: Boolean = false,
    val timeline: Timeline? = null,
    val isTyped: Boolean = true,
) {
    val waitsForAnOk: Boolean get() = !failed && ReplySteps.waitsForAnOk(timeline)
}

/** One chat. [pendingJobId] is set while Arty is still answering, so the reply survives the app closing. */
data class Conversation(
    val id: String = UUID.randomUUID().toString(),
    val title: String = "New chat",
    val model: String = DEFAULT_MODEL,
    val updated: Long = System.currentTimeMillis(),
    val messages: List<StoredMessage> = emptyList(),
    val pendingJobId: String? = null,
    val snoozedUntil: Long? = null,
    val pendingThinking: Boolean = false,
) {
    companion object {
        const val DEFAULT_MODEL = MainModel.ID
        const val TITLE_LENGTH = 40
    }
}

/** Chats as one small JSON file each in the app's private storage. Nothing leaves the phone except what is sent to Arty. */
class ConversationStore(root: File) : ConversationStorage {
    private companion object {
        const val DELIVERY_RULES = 3
    }

    private val folder = File(root, "conversations").apply { mkdirs() }

    override fun list(): List<Conversation> =
        folder.listFiles { file -> file.extension == "json" }.orEmpty()
            .mapNotNull { file -> runCatching { decode(JSONObject(file.readText())) }.getOrNull() }
            .sortedByDescending { it.updated }

    override fun load(id: String): Conversation? =
        File(folder, "$id.json").takeIf { it.exists() }?.let { runCatching { decode(JSONObject(it.readText())) }.getOrNull() }

    override fun save(conversation: Conversation) {
        val target = File(folder, "${conversation.id}.json")
        val temporary = File(folder, "${conversation.id}.json.tmp")
        temporary.writeText(encode(conversation).toString())
        temporary.renameTo(target)
    }

    fun dropHeldMessages(): Int {
        var dropped = 0
        list().forEach { conversation ->
            val kept = conversation.messages.filter { it.delivery == null }
            if (kept.size == conversation.messages.size) return@forEach
            dropped += conversation.messages.size - kept.size
            save(conversation.copy(messages = kept, pendingJobId = null, pendingThinking = false))
        }
        return dropped
    }

    private fun savedDelivery(message: JSONObject): Delivery? {
        val saved = Delivery.entries.firstOrNull { it.name == message.optString("delivery") } ?: return null
        val waitedUnderOlderRules = saved == Delivery.WAITING && message.optInt("deliveryRules") < DELIVERY_RULES
        return if (waitedUnderOlderRules) Delivery.UNSURE else saved
    }

    fun delete(id: String) {
        File(folder, "$id.json").delete()
    }

    private fun encode(conversation: Conversation) = JSONObject()
        .put("id", conversation.id)
        .put("title", conversation.title)
        .put("model", conversation.model)
        .put("updated", conversation.updated)
        .put("pendingJobId", conversation.pendingJobId ?: JSONObject.NULL)
        .put("snoozedUntil", conversation.snoozedUntil ?: JSONObject.NULL)
        .put("pendingThinking", conversation.pendingThinking)
        .put("messages", JSONArray().apply {
            conversation.messages.forEach { message ->
                put(JSONObject()
                    .put("role", message.role)
                    .put("content", message.content)
                    .put("time", message.time)
                    .put("tools", JSONArray(message.tools))
                    .put("failed", message.failed)
                    .put("typed", message.isTyped)
                    .put("phoneAction", message.phoneAction ?: JSONObject.NULL)
                    .put("arty", message.report?.toJson() ?: JSONObject.NULL)
                    .put("rating", message.rating ?: JSONObject.NULL)
                    .put("ratingId", message.ratingId ?: JSONObject.NULL)
                    .put("noRating", message.noRating)
                    .put("ratedText", message.ratedText ?: JSONObject.NULL)
                    .put("turnId", message.turnId ?: JSONObject.NULL)
                    .put("delivery", message.delivery?.name ?: JSONObject.NULL)
                    .put("deliveryRules", DELIVERY_RULES)
                    .put("attempts", message.attempts)
                    .put("retryAt", message.retryAt)
                    .put("mayBeTaken", message.mayBeTaken)
                    .put("timeline", message.timeline?.let(ReplySteps::toJson) ?: JSONObject.NULL)
                    .put("attachments", JSONArray().apply {
                        message.attachments.forEach {
                            put(JSONObject().put("id", it.fileId).put("name", it.name).put("mime", it.mime).put("kind", it.kind).put("size", it.size))
                        }
                    }))
            }
        })

    private fun decode(json: JSONObject): Conversation {
        val messages = json.optJSONArray("messages") ?: JSONArray()
        return Conversation(
            id = json.getString("id"),
            title = json.optString("title", "Chat"),
            model = TurnStatus.savedModel(json.optString("model", Conversation.DEFAULT_MODEL)),
            updated = json.optLong("updated"),
            pendingJobId = if (json.isNull("pendingJobId")) null else json.optString("pendingJobId"),
            snoozedUntil = if (json.isNull("snoozedUntil")) null else json.optLong("snoozedUntil"),
            pendingThinking = json.optBoolean("pendingThinking"),
            messages = (0 until messages.length()).map { index ->
                val message = messages.getJSONObject(index)
                val tools = message.optJSONArray("tools") ?: JSONArray()
                val attachments = message.optJSONArray("attachments") ?: JSONArray()
                StoredMessage(
                    role = message.getString("role"),
                    content = message.getString("content"),
                    time = message.optLong("time"),
                    tools = (0 until tools.length()).map { tools.getString(it) },
                    failed = message.optBoolean("failed"),
                    isTyped = message.optBoolean("typed", true),
                    phoneAction = if (message.isNull("phoneAction")) null else message.optString("phoneAction"),
                    report = TurnReport.fromJson(message.optJSONObject("arty")),
                    rating = if (message.isNull("rating")) null else message.optString("rating"),
                    ratingId = if (message.isNull("ratingId")) null else message.optLong("ratingId"),
                    noRating = message.optBoolean("noRating"),
                    ratedText = if (message.isNull("ratedText")) null else message.optString("ratedText"),
                    turnId = if (message.isNull("turnId")) null else message.optString("turnId"),
                    delivery = savedDelivery(message),
                    attempts = message.optInt("attempts"),
                    retryAt = message.optLong("retryAt"),
                    mayBeTaken = message.optBoolean("mayBeTaken"),
                    timeline = ReplySteps.stored(ReplySteps.read(message.optJSONObject("timeline"))),
                    attachments = (0 until attachments.length()).map { at ->
                        val file = attachments.getJSONObject(at)
                        Attachment(file.getString("id"), file.optString("name"), file.optString("mime"), file.optString("kind", "other"), file.optLong("size"))
                    },
                )
            },
        )
    }
}
