package app.arty.core

import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipInputStream

class NumpyArray(val shape: List<Int>, val values: FloatArray)

object NumpyFile {
    private const val ENDING = ".npy"
    private const val MAGIC_BYTES = 6
    private const val HEADER_START = 10
    private const val HEADER_LENGTH_AT = 8
    private val MAGIC = byteArrayOf(0x93.toByte()) + "NUMPY".toByteArray()
    private val SHAPE = Regex("'shape': \\(([^)]*)\\)")

    fun readAll(file: InputStream): Map<String, NumpyArray> = ZipInputStream(file).use { zip ->
        generateSequence { zip.nextEntry }.associate { it.name.removeSuffix(ENDING) to read(zip.readBytes()) }
    }

    private fun read(bytes: ByteArray): NumpyArray {
        val data = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        require(bytes.size > HEADER_START && bytes.copyOf(MAGIC_BYTES).contentEquals(MAGIC) && bytes[MAGIC_BYTES].toInt() == 1) { "not a numpy array of version 1" }
        val start = HEADER_START + (data.getShort(HEADER_LENGTH_AT).toInt() and 0xffff)
        val header = String(bytes, HEADER_START, start - HEADER_START, Charsets.ISO_8859_1)
        require("'descr': '<f4'" in header && "'fortran_order': False" in header) { "only plain 32 bit numbers can be read" }
        val shape = requireNotNull(SHAPE.find(header)) { "a numpy array without a shape" }.groupValues[1].split(",").map { it.trim() }.filter { it.isNotEmpty() }.map { it.toInt() }
        val values = FloatArray(shape.fold(1, Int::times))
        data.position(start)
        data.asFloatBuffer().get(values)
        return NumpyArray(shape, values)
    }
}
