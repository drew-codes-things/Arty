package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

class ArtyBoxWebViewSizeTest {
    private val screen = File("src/main/kotlin/app/arty/ui/ArtyBoxScreen.kt").readText()

    @Test
    fun `the artybox webview fills its space so the page sees the real screen height`() {
        assertTrue(screen.contains("layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)"))
    }

    @Test
    fun `the artybox webview makes room for the keyboard so the text box stays visible`() {
        assertTrue(screen.contains("modifier = Modifier.fillMaxSize().imePadding()"))
    }
}
