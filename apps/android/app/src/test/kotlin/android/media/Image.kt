package android.media

import java.nio.ByteBuffer

class Image(val width: Int, val height: Int, val planes: Array<Plane>) : AutoCloseable {
    var isOpen = true

    override fun close() {
        isOpen = false
    }

    class Plane(val buffer: ByteBuffer, val rowStride: Int, val pixelStride: Int)
}
