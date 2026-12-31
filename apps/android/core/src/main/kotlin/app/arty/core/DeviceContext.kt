package app.arty.core

private val TYPED_NOTE_TAG = Regex("<(\\s*/?\\s*(?:context|screen)\\b[^<>]*)>", RegexOption.IGNORE_CASE)
private const val TYPED_NOTE_TAG_ESCAPED = "‹\$1›"

enum class PhonePower(val words: String) {
    CHARGING(" and charging"),
    PLUGGED_IN(" and plugged in"),
    ON_BATTERY(", not charging"),
}

fun batteryNote(percent: Int?, power: PhonePower): String {
    if (percent == null || percent !in 0..100) return ""
    return "the phone is at $percent% battery${power.words}"
}

fun withTypedTagsEscaped(text: String): String = TYPED_NOTE_TAG.replace(text, TYPED_NOTE_TAG_ESCAPED)

fun withDeviceNote(messages: List<ChatMessage>, note: String): List<ChatMessage> {
    val typed = messages.map { if (it.role == "user") it.copy(content = withTypedTagsEscaped(it.content)) else it }
    val last = typed.indexOfLast { it.role == "user" }
    if (note.isBlank() || last < 0) return typed
    return typed.mapIndexed { index, message ->
        if (index == last) message.copy(content = "${message.content}\n\n<context>$note</context>") else message
    }
}

fun withScreenNote(messages: List<ChatMessage>, note: String): List<ChatMessage> {
    val last = messages.indexOfLast { it.role == "user" }
    if (note.isBlank() || last < 0) return messages
    return messages.mapIndexed { index, message -> if (index == last) message.copy(content = "${message.content}\n\n$note") else message }
}
