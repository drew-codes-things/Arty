package app.arty.ui

import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class LiveCameraViewsTest {
    @Test
    fun `the sign is one row until the text would be squeezed, then two`() {
        assertFalse(needsTwoRows(widthDp = 320f, fontScale = 1f))
        assertFalse(needsTwoRows(widthDp = 411f, fontScale = 1.3f))
        assertTrue(needsTwoRows(widthDp = 320f, fontScale = 2f))
        assertTrue(needsTwoRows(widthDp = 360f, fontScale = 2f))
        assertFalse(needsTwoRows(widthDp = 640f, fontScale = 2f))
    }

    @Test
    fun `the page is secret while the camera is on, and after it until the page is in front again`() {
        for (isFocused in listOf(true, false)) assertTrue(staysHidden(isWatching = true, isFocused, isHiddenNow = false))
        assertTrue(staysHidden(isWatching = false, isFocused = false, isHiddenNow = true))
        assertFalse(staysHidden(isWatching = false, isFocused = true, isHiddenNow = true))
        assertFalse(staysHidden(isWatching = false, isFocused = false, isHiddenNow = false))
    }

    @Test
    fun `the page under the sign gives up the top edge only, and nothing without a sign`() {
        val edges = WindowInsets(left = 1, top = 2, right = 3, bottom = 4)
        fun sides(insets: WindowInsets) = Density(1f).let {
            listOf(insets.getLeft(it, LayoutDirection.Ltr), insets.getTop(it), insets.getRight(it, LayoutDirection.Ltr), insets.getBottom(it))
        }
        assertEquals(listOf(0, 2, 0, 0), sides(topTakenBySign(isTaken = true, edges)))
        assertEquals(listOf(0, 0, 0, 0), sides(topTakenBySign(isTaken = false, edges)))
    }
}
