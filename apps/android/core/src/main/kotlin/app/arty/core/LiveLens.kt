package app.arty.core

interface CameraShot : AutoCloseable {
    fun frame(): CameraFrame
}

interface CameraHardware<Reader : AutoCloseable, Device : AutoCloseable> {
    interface Events<Device> {
        fun opened(device: Device)
        fun gone(device: Device)
        fun configured(startPictures: () -> Unit)
        fun failed()
        fun looked(take: () -> CameraShot?)
    }

    fun sides(): Set<CameraSide>
    fun reader(side: CameraSide, events: Events<Device>): Reader?
    fun open(side: CameraSide, events: Events<Device>)
    fun watch(device: Device, reader: Reader, events: Events<Device>)
}

class LiveLens<Reader : AutoCloseable, Device : AutoCloseable>(
    private val hardware: CameraHardware<Reader, Device>,
    private val clockMs: () -> Long,
) : LiveCameraEye {
    private var current: Opening? = null

    override fun sides(): Set<CameraSide> = hardware.sides()

    override fun open(side: CameraSide, watcher: LiveCameraEye.Watcher) {
        close()
        current = Opening(watcher).also { it.open(side) }
    }

    override fun close() {
        current?.close()
        current = null
    }

    private inner class Opening(private val watcher: LiveCameraEye.Watcher) : CameraHardware.Events<Device> {
        private var isClosed = false
        private var device: Device? = null
        private var reader: Reader? = null
        private var sawAt: Long? = null

        fun open(side: CameraSide) = orLost {
            reader = hardware.reader(side, this) ?: return@orLost failed()
            hardware.open(side, this)
        }

        override fun opened(device: Device) {
            if (isClosed) return device.close()
            this.device = device
            reader?.let { orLost { hardware.watch(device, it, this) } }
        }

        override fun gone(device: Device) {
            device.close()
            failed()
        }

        override fun configured(startPictures: () -> Unit) {
            if (isClosed) return
            orLost {
                startPictures()
                watcher.opened()
            }
        }

        override fun failed() {
            if (isClosed) return
            close()
            watcher.lost()
        }

        override fun looked(take: () -> CameraShot?) {
            if (isClosed) return
            take()?.use { shot ->
                val now = clockMs()
                if (sawAt?.let { now - it < LOOK_EVERY_MS } == true) return
                sawAt = now
                watcher.saw(shot.frame())
            }
        }

        fun close() {
            isClosed = true
            device?.close()
            device = null
            reader?.close()
            reader = null
        }

        private fun orLost(step: () -> Unit) = try {
            step()
        } catch (error: SecurityException) {
            failed()
        } catch (error: IllegalArgumentException) {
            failed()
        } catch (error: IllegalStateException) {
            failed()
        }
    }

    private companion object {
        const val LOOK_EVERY_MS = 200L
    }
}
