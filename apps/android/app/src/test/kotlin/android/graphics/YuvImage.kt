package android.graphics

import java.io.OutputStream

class YuvImage(val yuvData: ByteArray, val yuvFormat: Int, val width: Int, val height: Int, val strides: IntArray?) {
    fun compressToJpeg(rectangle: Rect, quality: Int, stream: OutputStream): Boolean {
        qualities += quality
        return true
    }

    companion object {
        val qualities = mutableListOf<Int>()
    }
}
