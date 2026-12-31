package app.arty.core

object FloatingMenu {
    fun hangsFrom(selectionBottom: Int, signBottom: Int, screenBottom: Int, height: Int): Int? {
        val lowest = screenBottom - height
        return if (lowest < signBottom) null else selectionBottom.coerceIn(signBottom, lowest)
    }
}
