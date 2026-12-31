package app.arty.core

object ComposerNumbers {
    private const val MOST_SPARE_LINES = 1
    data class Spot(val x: Int, val line: Int)

    val WIDEST = ChatStats(turns = 99, steps = 999, tokensPerSecond = 999.0, tokens = 999_900, cacheHit = 100, contextUsed = 100)

    fun parts(stats: ChatStats): List<String> = TurnStatus.statusLine(stats).flatMap { it.split(" · ") }

    fun place(widths: List<Int>, gap: Int, room: Int): List<Spot> {
        var next = 0
        var line = 0
        return widths.map { width ->
            if (next > 0 && next + width > room) {
                next = 0
                line++
            }
            Spot(next, line).also { next += width + gap }
        }
    }

    fun lineCount(spots: List<Spot>): Int = spots.lastOrNull()?.let { it.line + 1 } ?: 0

    fun keptLines(used: Int, widest: Int): Int = maxOf(used, minOf(widest, used + MOST_SPARE_LINES))
}
