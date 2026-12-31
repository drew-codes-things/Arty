package app.arty.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

private class Part(val name: String) : AutoCloseable {
    var isOpen = true
    override fun close() {
        isOpen = false
    }
}

private class FakeHardware : CameraHardware<Part, Part> {
    val readers = mutableListOf<Part>()
    val opened = mutableListOf<CameraHardware.Events<Part>>()
    val watched = mutableListOf<Pair<Part, Part>>()
    var hasReader = true
    var problem: RuntimeException? = null

    override fun sides() = setOf(CameraSide.Back)
    override fun reader(side: CameraSide, events: CameraHardware.Events<Part>) =
        if (hasReader) Part("reader").also { readers += it } else null
    override fun open(side: CameraSide, events: CameraHardware.Events<Part>) {
        problem?.let { throw it }
        opened += events
    }
    override fun watch(device: Part, reader: Part, events: CameraHardware.Events<Part>) {
        problem?.let { throw it }
        watched += device to reader
    }
}

private class FakeShot : CameraShot {
    var isOpen = true
    override fun frame() = frameOf(64, 48) { _, _ -> 1 }
    override fun close() {
        isOpen = false
    }
}

class LiveLensTest {
    private var now = 0L
    private val hardware = FakeHardware()
    private val lens = LiveLens(hardware) { now }
    private val told = mutableListOf<String>()
    private val watcher = object : LiveCameraEye.Watcher {
        override fun opened() { told += "opened" }
        override fun saw(frame: CameraFrame) { told += "saw" }
        override fun lost() { told += "lost" }
    }

    private fun opened(): Pair<Part, CameraHardware.Events<Part>> {
        lens.open(CameraSide.Back, watcher)
        val device = Part("camera")
        hardware.opened.last().opened(device)
        hardware.opened.last().configured {}
        return device to hardware.opened.last()
    }

    @Test
    fun `an open camera shows pictures, and closing it closes the camera and its reader`() {
        val (device, events) = opened()
        events.looked { FakeShot() }
        assertEquals(listOf("opened", "saw"), told)
        assertEquals(device to hardware.readers.single(), hardware.watched.single())
        lens.close()
        assertFalse(device.isOpen)
        assertFalse(hardware.readers.single().isOpen)
    }

    @Test
    fun `a camera that opens after the end is closed at once and never used`() {
        lens.open(CameraSide.Back, watcher)
        lens.close()
        val late = Part("camera")
        hardware.opened.single().opened(late)
        hardware.opened.single().configured { error("it is closed") }
        assertFalse(late.isOpen)
        assertTrue(hardware.watched.isEmpty() && told.isEmpty())
    }

    @Test
    fun `no picture is taken after the end`() {
        val (_, events) = opened()
        lens.close()
        events.looked { error("the reader is closed") }
        assertEquals(listOf("opened"), told)
    }

    @Test
    fun `a camera that is taken away is closed and told once`() {
        val (device, events) = opened()
        events.gone(device)
        events.gone(device)
        events.failed()
        assertFalse(device.isOpen)
        assertFalse(hardware.readers.single().isOpen)
        assertEquals(listOf("opened", "lost"), told)
    }

    @Test
    fun `a camera that Android refuses is lost, whenever it refuses`() {
        for (problem in listOf(SecurityException(), IllegalArgumentException(), IllegalStateException())) {
            told.clear()
            hardware.problem = problem
            lens.open(CameraSide.Back, watcher)
            assertEquals(listOf("lost"), told)
            hardware.problem = null
            told.clear()
            lens.open(CameraSide.Back, watcher)
            hardware.problem = problem
            val device = Part("camera")
            hardware.opened.last().opened(device)
            assertEquals(listOf("lost"), told)
            assertFalse(device.isOpen)
        }
        assertTrue(hardware.readers.none { it.isOpen })
    }

    @Test
    fun `a camera without a fitting picture size is lost and not opened`() {
        hardware.hasReader = false
        lens.open(CameraSide.Back, watcher)
        assertEquals(listOf("lost"), told)
        assertTrue(hardware.opened.isEmpty())
    }

    @Test
    fun `opening the other side closes the first`() {
        val (first, _) = opened()
        lens.open(CameraSide.Front, watcher)
        assertFalse(first.isOpen)
    }

    @Test
    fun `five pictures a second at most, and every one taken is given back`() {
        val (_, events) = opened()
        val shots = List(3) { FakeShot() }
        for ((at, shot) in listOf(0L, 199L, 200L).zip(shots)) {
            now = at
            events.looked { shot }
        }
        events.looked { null }
        assertEquals(listOf("opened", "saw", "saw"), told)
        assertTrue(shots.none { it.isOpen })
    }

    @Test
    fun `a camera that is taken away while its pictures start is lost, not open`() {
        lens.open(CameraSide.Back, watcher)
        hardware.opened.single().configured { error("gone") }
        assertEquals(listOf("lost"), told)
    }
}
