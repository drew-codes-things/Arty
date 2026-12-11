package app.arty.ui

object ScrollTail {
    fun of(lastContent: String?, thinking: Boolean): Int = if (thinking) -1 else lastContent?.length ?: 0
}
