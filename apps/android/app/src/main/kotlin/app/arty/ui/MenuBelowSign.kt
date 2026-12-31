package app.arty.ui

import android.graphics.Rect
import android.view.ActionMode
import android.view.View
import app.arty.core.FloatingMenu

private const val MENU_HEIGHT_DP = 128
private const val GAP_DP = 16

private class MenuBelowSign(
    private val menu: ActionMode.Callback,
    private val source: View,
    private val signBottom: () -> Int,
    private val onNoRoom: () -> Unit,
) : ActionMode.Callback2(), ActionMode.Callback by menu {
    override fun onGetContentRect(mode: ActionMode, view: View, outRect: Rect) {
        if (menu is ActionMode.Callback2) menu.onGetContentRect(mode, source, outRect) else outRect.set(0, 0, source.width, source.height)
        val (left, top) = IntArray(2).also(source::getLocationInWindow)
        outRect.offset(left, top)
        val sign = signBottom()
        if (sign == 0) return
        val screen = Rect().also(view::getWindowVisibleDisplayFrame)
        val density = view.resources.displayMetrics.density
        val bottom = FloatingMenu.hangsFrom(outRect.bottom, sign + (GAP_DP * density).toInt(), screen.bottom, (MENU_HEIGHT_DP * density).toInt())
            ?: return onNoRoom()
        outRect.set(outRect.left, 0, outRect.right, bottom)
    }
}

fun menuBelowSign(page: View, source: View, menu: ActionMode.Callback, signBottom: () -> Int, onNoRoom: () -> Unit): ActionMode? =
    page.startActionMode(MenuBelowSign(menu, source, signBottom, onNoRoom), ActionMode.TYPE_FLOATING)
