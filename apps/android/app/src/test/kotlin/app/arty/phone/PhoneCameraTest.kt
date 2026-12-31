package app.arty.phone

import android.graphics.YuvImage
import android.media.Image
import app.arty.core.CameraFrame
import app.arty.core.CameraHardware
import app.arty.core.CameraSide
import app.arty.core.FramePlane
import app.arty.core.LiveCameraEye
import app.arty.core.LiveLens
import java.nio.ByteBuffer
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse

private class PictureSource(private val image: Image) : CameraHardware<AutoCloseable, AutoCloseable> {
    override fun sides() = setOf(CameraSide.Back)
    override fun reader(side: CameraSide, events: CameraHardware.Events<AutoCloseable>) = AutoCloseable {}
    override fun open(side: CameraSide, events: CameraHardware.Events<AutoCloseable>) = events.looked { PictureShot(image) { 0 } }
    override fun watch(device: AutoCloseable, reader: AutoCloseable, events: CameraHardware.Events<AutoCloseable>) = Unit
}

class PhoneCameraTest {
    private fun plane(size: Int, rowStride: Int) = Image.Plane(ByteBuffer.wrap(ByteArray(size) { 7 }), rowStride, 1)

    @Test
    fun `Android gets every camera image back once it was looked at`() {
        val image = Image(4, 2, arrayOf(plane(8, 4), plane(2, 2), plane(2, 2)))
        val seen = mutableListOf<CameraFrame>()
        LiveLens(PictureSource(image)) { 0 }.open(CameraSide.Back, object : LiveCameraEye.Watcher {
            override fun opened() = Unit
            override fun saw(frame: CameraFrame) { seen += frame }
            override fun lost() = Unit
        })
        assertEquals(listOf(4 to 2), seen.map { it.width to it.height })
        assertFalse(image.isOpen)
    }

    @Test
    fun `a picture for the server is a small JPEG of quality 70, as in the other apps`() {
        YuvImage.qualities.clear()
        jpegOf(CameraFrame(4, 2, FramePlane(ByteArray(8), 4, 1), FramePlane(ByteArray(2), 2, 1), FramePlane(ByteArray(2), 2, 1), 0))
        assertEquals(listOf(70), YuvImage.qualities)
    }
}
