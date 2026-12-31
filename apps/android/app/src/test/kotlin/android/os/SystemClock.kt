package android.os

object SystemClock {
    var now = 0L

    @JvmStatic
    fun elapsedRealtime(): Long = now

    @JvmStatic
    fun uptimeMillis(): Long = now
}
