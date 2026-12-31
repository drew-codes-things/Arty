package app.arty.phone

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.SessionConfiguration
import android.hardware.display.DisplayManager
import android.media.Image
import android.media.ImageReader
import android.os.Handler
import android.os.Looper
import android.view.Display
import androidx.core.content.ContextCompat
import app.arty.core.CameraFrame
import app.arty.core.CameraHardware
import app.arty.core.CameraShot
import app.arty.core.CameraSide
import app.arty.core.FramePlane
import app.arty.core.LivePicture
import app.arty.core.PictureSize
import java.io.ByteArrayOutputStream

fun jpegOf(frame: CameraFrame): ByteArray {
    val picture = LivePicture.upright(frame)
    val jpeg = ByteArrayOutputStream()
    YuvImage(picture.nv21, ImageFormat.NV21, picture.width, picture.height, null)
        .compressToJpeg(Rect(0, 0, picture.width, picture.height), LivePicture.JPEG_QUALITY, jpeg)
    return jpeg.toByteArray()
}

class LensCallback(private val events: CameraHardware.Events<CameraDevice>) : CameraDevice.StateCallback() {
    override fun onOpened(camera: CameraDevice) = events.opened(camera)
    override fun onDisconnected(camera: CameraDevice) = events.gone(camera)
    override fun onError(camera: CameraDevice, error: Int) = events.gone(camera)
}

class PictureShot(private val image: Image, private val clockwiseTurn: () -> Int) : CameraShot {
    override fun frame(): CameraFrame {
        val (luma, blueness, redness) = image.planes.map { FramePlane(ByteArray(it.buffer.remaining()).also(it.buffer::get), it.rowStride, it.pixelStride) }
        return CameraFrame(image.width, image.height, luma, blueness, redness, clockwiseTurn())
    }

    override fun close() = image.close()
}

class PhoneCamera(private val context: Context) : CameraHardware<ImageReader, CameraDevice> {
    private val cameras = context.getSystemService(CameraManager::class.java)
    private val displays = context.getSystemService(DisplayManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private var ids = emptyMap<CameraSide, String>()

    override fun sides(): Set<CameraSide> {
        if (ids.isEmpty()) ids = foundIds()
        return ids.keys
    }

    private fun foundIds(): Map<CameraSide, String> = try {
        val all = cameras.cameraIdList.toList()
        SIDES.mapNotNull { (facing, side) ->
            all.firstOrNull { cameras.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == facing }?.let { side to it }
        }.toMap()
    } catch (error: CameraAccessException) {
        emptyMap()
    }

    override fun reader(side: CameraSide, events: CameraHardware.Events<CameraDevice>): ImageReader? = asking {
        val about = cameras.getCameraCharacteristics(ids.getValue(side))
        val sensorTurn = about.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
        val offered = about.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)?.getOutputSizes(ImageFormat.YUV_420_888).orEmpty()
        val size = LivePicture.captureSize(offered.map { PictureSize(it.width, it.height) }) ?: return@asking null
        ImageReader.newInstance(size.width, size.height, ImageFormat.YUV_420_888, IMAGES_HELD).apply {
            setOnImageAvailableListener({ from -> events.looked { from.acquireLatestImage()?.let { image -> PictureShot(image) { clockwiseTurn(sensorTurn, side) } } } }, main)
        }
    }

    @SuppressLint("MissingPermission")
    override fun open(side: CameraSide, events: CameraHardware.Events<CameraDevice>) =
        asking { cameras.openCamera(ids.getValue(side), LensCallback(events), main) }

    override fun watch(device: CameraDevice, reader: ImageReader, events: CameraHardware.Events<CameraDevice>) = asking {
        val request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply { addTarget(reader.surface) }.build()
        val whenReady = object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(session: CameraCaptureSession) = events.configured {
                asking { session.setRepeatingRequest(request, null, main) }
            }

            override fun onConfigureFailed(session: CameraCaptureSession) = events.failed()
        }
        device.createCaptureSession(
            SessionConfiguration(SessionConfiguration.SESSION_REGULAR, listOf(OutputConfiguration(reader.surface)), ContextCompat.getMainExecutor(context), whenReady),
        )
    }

    private fun <T> asking(step: () -> T): T = try {
        step()
    } catch (error: CameraAccessException) {
        throw IllegalStateException("Android refuses the camera", error)
    }

    private fun clockwiseTurn(sensorTurn: Int, side: CameraSide): Int =
        LivePicture.clockwiseTurn(sensorTurn, displays.getDisplay(Display.DEFAULT_DISPLAY).rotation * QUARTER_TURN, side)

    private companion object {
        val SIDES = listOf(CameraCharacteristics.LENS_FACING_BACK to CameraSide.Back, CameraCharacteristics.LENS_FACING_FRONT to CameraSide.Front)
        const val IMAGES_HELD = 2
        const val QUARTER_TURN = 90
    }
}
