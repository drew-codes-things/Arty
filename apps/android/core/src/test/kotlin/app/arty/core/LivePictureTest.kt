package app.arty.core

import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

private const val ROW_PADDING = 3

internal fun frameOf(width: Int, height: Int, turn: Int = 0, luma: (Int, Int) -> Int): CameraFrame {
    fun plane(across: Int, down: Int, pixelStride: Int, value: (Int, Int) -> Int): FramePlane {
        val rowStride = across * pixelStride + ROW_PADDING
        val bytes = ByteArray(rowStride * down)
        for (y in 0 until down) for (x in 0 until across) bytes[y * rowStride + x * pixelStride] = value(x, y).toByte()
        return FramePlane(bytes, rowStride, pixelStride)
    }
    return CameraFrame(width, height, plane(width, height, 1, luma), plane(width / 2, height / 2, 2) { x, _ -> 100 + x }, plane(width / 2, height / 2, 2) { x, _ -> 150 + x }, turn)
}

class LivePictureTest {
    private fun numbered(turn: Int) = frameOf(4, 2, turn) { x, y -> 10 * y + x }

    private fun lumaOf(frame: CameraFrame) = LivePicture.upright(frame).let { it.nv21.take(it.width * it.height).map(Byte::toInt) }

    @Test
    fun `sizes stay small and even`() {
        assertEquals(PictureSize(768, 432), LivePicture.smallSize(1920, 1080))
        assertEquals(PictureSize(432, 768), LivePicture.smallSize(1080, 1920))
        assertEquals(PictureSize(640, 480), LivePicture.smallSize(640, 480))
        assertEquals(PictureSize(768, 574), LivePicture.smallSize(1000, 749))
    }

    @Test
    fun `the camera is asked for the largest picture that needs no shrinking`() {
        val sizes = listOf(PictureSize(1920, 1080), PictureSize(320, 240), PictureSize(640, 480), PictureSize(1024, 768))
        assertEquals(PictureSize(640, 480), LivePicture.captureSize(sizes))
        assertEquals(PictureSize(1024, 768), LivePicture.captureSize(listOf(PictureSize(1920, 1080), PictureSize(1024, 768))))
        assertEquals(null, LivePicture.captureSize(emptyList()))
    }

    @Test
    fun `the turn follows the sensor, the side and how the phone is held`() {
        assertEquals(90, LivePicture.clockwiseTurn(sensor = 90, display = 0, side = CameraSide.Back))
        assertEquals(0, LivePicture.clockwiseTurn(sensor = 90, display = 90, side = CameraSide.Back))
        assertEquals(180, LivePicture.clockwiseTurn(sensor = 90, display = 270, side = CameraSide.Back))
        assertEquals(270, LivePicture.clockwiseTurn(sensor = 270, display = 0, side = CameraSide.Front))
        assertEquals(0, LivePicture.clockwiseTurn(sensor = 270, display = 90, side = CameraSide.Front))
    }

    @Test
    fun `a picture is turned upright whatever way the sensor sits`() {
        assertEquals(listOf(0, 1, 2, 3, 10, 11, 12, 13), lumaOf(numbered(0)))
        assertEquals(listOf(10, 0, 11, 1, 12, 2, 13, 3), lumaOf(numbered(90)))
        assertEquals(listOf(13, 12, 11, 10, 3, 2, 1, 0), lumaOf(numbered(180)))
        assertEquals(listOf(3, 13, 2, 12, 1, 11, 0, 10), lumaOf(numbered(270)))
        assertEquals(PictureSize(2, 4), LivePicture.upright(numbered(90)).let { PictureSize(it.width, it.height) })
    }

    @Test
    fun `colour goes with its place, red before blue`() {
        val colours = { turn: Int -> LivePicture.upright(numbered(turn)).let { it.nv21.drop(it.width * it.height).map { value -> value.toInt() and 0xFF } } }
        assertEquals(listOf(150, 100, 151, 101), colours(0))
        assertEquals(listOf(151, 101, 150, 100), colours(180))
        assertEquals(listOf(150, 100, 151, 101), colours(90))
        assertEquals(listOf(151, 101, 150, 100), colours(270))
    }

    @Test
    fun `the picture sent is never larger than the server takes`() {
        val sent = LivePicture.upright(frameOf(1920, 1080, 90) { _, _ -> 1 })
        assertEquals(PictureSize(432, 768), PictureSize(sent.width, sent.height))
        assertEquals(432 * 768 * 3 / 2, sent.nv21.size)
    }

    @Test
    fun `the preview is small, upright and opaque`() {
        val grey = CameraFrame(640, 480, FramePlane(ByteArray(640 * 480) { 128.toByte() }, 640, 1), FramePlane(ByteArray(320 * 240) { 128.toByte() }, 320, 1),
            FramePlane(ByteArray(320 * 240) { 128.toByte() }, 320, 1), 90)
        val preview = LivePicture.preview(grey)
        assertEquals(PictureSize(120, 160), PictureSize(preview.width, preview.height))
        assertEquals(120 * 160, preview.colours.size)
        assertEquals(setOf(0xFF808080.toInt()), preview.colours.toSet())
    }

    @Test
    fun `red looks red in the preview`() {
        val plane = { value: Int, across: Int, down: Int -> FramePlane(ByteArray(across * down) { value.toByte() }, across, 1) }
        val colour = LivePicture.preview(CameraFrame(64, 48, plane(76, 64, 48), plane(85, 32, 24), plane(255, 32, 24), 0)).colours.first()
        assertTrue(colour shr 16 and 0xFF > 240)
        assertTrue(colour shr 8 and 0xFF < 15)
        assertTrue(colour and 0xFF < 15)
    }

    @Test
    fun `the change between pictures is measured on small grey ones`() {
        val greys = LivePicture.greys(frameOf(640, 480) { x, _ -> if (x < 320) 10 else 200 })
        assertEquals(32 * 24, greys.size)
        assertContentEquals(IntArray(32) { if (it < 16) 10 else 200 }, greys.copyOf(32))
    }

    @Test
    fun `only a change that is large enough counts`() {
        val still = IntArray(100) { 100 }
        val withChanged = { count: Int, by: Int -> IntArray(100) { if (it < count) 100 + by else 100 } }
        assertTrue(LivePicture.hasChangedEnough(null, still))
        assertFalse(LivePicture.hasChangedEnough(still, withChanged(5, 100)))
        assertTrue(LivePicture.hasChangedEnough(still, withChanged(6, 100)))
        assertTrue(LivePicture.hasChangedEnough(still, withChanged(6, -100)))
        assertFalse(LivePicture.hasChangedEnough(still, withChanged(100, 15)))
    }
}
