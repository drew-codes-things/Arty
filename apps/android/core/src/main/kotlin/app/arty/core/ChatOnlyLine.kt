package app.arty.core

object ChatOnlyLine {
    private val LINE = Regex("""\s*This model can only talk, so nothing (?:else )?was done, sent, saved or set\.""")

    fun leftOutOf(reply: String): String = reply.replace(LINE, "")
}
