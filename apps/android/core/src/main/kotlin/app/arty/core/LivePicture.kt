package app.arty.core

import kotlin.math.abs
import kotlin.math.roundToInt

enum class CameraSide {
    Back, Front;

    val other: CameraSide get() = if (this == Back) Front else Back
}

data class PictureSize(val width: Int, val height: Int) {
    val longSide: Int get() = maxOf(width, height)
    val area: Int get() = width * height
}

class FramePlane(val bytes: ByteArray, private val rowStride: Int, private val pixelStride: Int) {
    fun at(x: Int, y: Int): Int = bytes[y * rowStride + x * pixelStride].toInt() and BYTE_MASK

    private companion object {
        const val BYTE_MASK = 0xFF
    }
}

class CameraFrame(
    val width: Int, val height: Int, val luma: FramePlane, val blueness: FramePlane, val redness: FramePlane, private val clockwiseTurn: Int,
) {
    private val isOnItsSide = clockwiseTurn == QUARTER || clockwiseTurn == THREE_QUARTERS

    val uprightSize: PictureSize get() = if (isOnItsSide) PictureSize(height, width) else PictureSize(width, height)

    inline fun eachUpright(size: PictureSize, step: Int = 1, visit: (sourceX: Int, sourceY: Int) -> Unit) {
        val whole = uprightSize
        for (y in 0 until size.height step step) for (x in 0 until size.width step step) {
            val uprightX = x * whole.width / size.width
            val uprightY = y * whole.height / size.height
            visit(sourceX(uprightX, uprightY), sourceY(uprightX, uprightY))
        }
    }

    fun sourceX(uprightX: Int, uprightY: Int): Int = when (clockwiseTurn) {
        QUARTER -> uprightY
        HALF -> width - 1 - uprightX
        THREE_QUARTERS -> width - 1 - uprightY
        else -> uprightX
    }

    fun sourceY(uprightX: Int, uprightY: Int): Int = when (clockwiseTurn) {
        QUARTER -> height - 1 - uprightX
        HALF -> height - 1 - uprightY
        THREE_QUARTERS -> uprightX
        else -> uprightY
    }

    private companion object {
        const val QUARTER = 90
        const val HALF = 180
        const val THREE_QUARTERS = 270
    }
}

class UprightPicture(val width: Int, val height: Int, val nv21: ByteArray)

class SmallPicture(val width: Int, val height: Int, val colours: IntArray)

object LivePicture {
    const val MOST_SIDE = 768
    const val JPEG_QUALITY = 70
    private const val PREVIEW_SIDE = 160
    private const val GREY_COLUMNS = 32
    private const val GREY_ROWS = 24
    private const val PIXEL_CHANGE = 20
    private const val CHANGED_SHARE = 0.06
    private const val WHOLE_TURN = 360
    private const val CHROMA_STEP = 2
    private const val NO_COLOUR = 128
    private const val RED_FROM_RED = 1.402
    private const val GREEN_FROM_BLUE = 0.344
    private const val GREEN_FROM_RED = 0.714
    private const val BLUE_FROM_BLUE = 1.772
    private const val MOST_LIGHT = 255
    private const val OPAQUE = 0xFF shl 24

    fun captureSize(offered: List<PictureSize>): PictureSize? =
        offered.filter { it.longSide <= MOST_SIDE }.maxByOrNull { it.area } ?: offered.minByOrNull { it.area }

    fun clockwiseTurn(sensor: Int, display: Int, side: CameraSide): Int =
        (if (side == CameraSide.Back) sensor - display + WHOLE_TURN else sensor + display) % WHOLE_TURN

    fun smallSize(width: Int, height: Int, mostSide: Int = MOST_SIDE): PictureSize {
        val scale = minOf(1.0, mostSide.toDouble() / maxOf(width, height))
        return PictureSize(even(width * scale), even(height * scale))
    }

    private fun even(length: Double): Int = maxOf(CHROMA_STEP, length.roundToInt() / CHROMA_STEP * CHROMA_STEP)

    fun upright(frame: CameraFrame): UprightPicture {
        val size = frame.uprightSize.let { smallSize(it.width, it.height) }
        val nv21 = ByteArray(size.area + size.area / CHROMA_STEP)
        var at = 0
        frame.eachUpright(size) { x, y -> nv21[at++] = frame.luma.at(x, y).toByte() }
        frame.eachUpright(size, CHROMA_STEP) { x, y ->
            nv21[at++] = frame.redness.at(x / CHROMA_STEP, y / CHROMA_STEP).toByte()
            nv21[at++] = frame.blueness.at(x / CHROMA_STEP, y / CHROMA_STEP).toByte()
        }
        return UprightPicture(size.width, size.height, nv21)
    }

    fun preview(frame: CameraFrame): SmallPicture {
        val size = frame.uprightSize.let { smallSize(it.width, it.height, PREVIEW_SIDE) }
        val colours = IntArray(size.area)
        var at = 0
        frame.eachUpright(size) { x, y ->
            colours[at++] = colour(frame.luma.at(x, y), frame.blueness.at(x / CHROMA_STEP, y / CHROMA_STEP) - NO_COLOUR, frame.redness.at(x / CHROMA_STEP, y / CHROMA_STEP) - NO_COLOUR)
        }
        return SmallPicture(size.width, size.height, colours)
    }

    private fun colour(light: Int, blueness: Int, redness: Int): Int {
        val red = shade(light + RED_FROM_RED * redness)
        val green = shade(light - GREEN_FROM_BLUE * blueness - GREEN_FROM_RED * redness)
        val blue = shade(light + BLUE_FROM_BLUE * blueness)
        return OPAQUE or (red shl 16) or (green shl 8) or blue
    }

    private fun shade(value: Double): Int = value.roundToInt().coerceIn(0, MOST_LIGHT)

    fun greys(frame: CameraFrame): IntArray = IntArray(GREY_COLUMNS * GREY_ROWS) { cell ->
        val columns = part(cell % GREY_COLUMNS, GREY_COLUMNS, frame.width)
        val rows = part(cell / GREY_COLUMNS, GREY_ROWS, frame.height)
        var sum = 0
        for (y in rows) for (x in columns) sum += frame.luma.at(x, y)
        sum / (columns.count() * rows.count())
    }

    private fun part(index: Int, parts: Int, length: Int): IntRange {
        val first = index * length / parts
        return first until maxOf(first + 1, (index + 1) * length / parts)
    }

    fun hasChangedEnough(before: IntArray?, now: IntArray): Boolean {
        if (before == null || before.size != now.size) return true
        return now.indices.count { abs(now[it] - before[it]) > PIXEL_CHANGE } >= CHANGED_SHARE * now.size
    }
}
