package android.hardware.camera2

class CameraDevice : AutoCloseable {
    var isOpen = true

    override fun close() {
        isOpen = false
    }

    abstract class StateCallback {
        abstract fun onOpened(camera: CameraDevice)
        abstract fun onDisconnected(camera: CameraDevice)
        abstract fun onError(camera: CameraDevice, error: Int)
    }
}
