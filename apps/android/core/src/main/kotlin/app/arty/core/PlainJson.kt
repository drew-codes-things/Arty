package app.arty.core

import org.json.JSONArray
import org.json.JSONObject
import java.math.BigDecimal
import kotlin.math.abs

internal object PlainJson {
    private const val LARGEST_WHOLE = 1e15

    fun read(value: Any?): Any? = when (value) {
        null, JSONObject.NULL -> null
        is JSONObject -> readObject(value)
        is JSONArray -> (0 until value.length()).map { read(value.opt(it)) }
        is Int, is Long -> (value as Number).toLong()
        is Number -> number(value.toDouble())
        else -> value
    }

    fun readObject(value: JSONObject): Map<String, Any?> = value.keys().asSequence().associateWith { read(value.opt(it)) }

    fun write(value: Any?): Any = when (value) {
        null -> JSONObject.NULL
        is Map<*, *> -> JSONObject().also { written -> value.forEach { (name, found) -> written.put(name.toString(), write(found)) } }
        is List<*> -> JSONArray().also { written -> value.forEach { written.put(write(it)) } }
        else -> value
    }

    fun number(value: Double): Any = if (value % 1.0 == 0.0 && abs(value) < LARGEST_WHOLE) value.toLong() else value

    fun text(value: Any?): String = when (value) {
        null -> ""
        is Double -> BigDecimal(value.toString()).toPlainString()
        else -> value.toString()
    }
}
