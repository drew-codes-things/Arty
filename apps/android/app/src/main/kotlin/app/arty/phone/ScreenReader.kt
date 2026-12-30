package app.arty.phone

import android.accessibilityservice.AccessibilityService
import android.graphics.Rect
import android.os.Build
import android.text.InputType
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import app.arty.core.ScreenField
import app.arty.core.ScreenList
import app.arty.core.ScreenSeen

class FrontWindow(val root: AccessibilityNodeInfo?, val title: String = "", val top: Int = 0, val isWholeWidth: Boolean = true, val pixelsPerDp: Float = 1f) {
    fun hasInHeader(node: AccessibilityNodeInfo, role: ScreenField.Role): Boolean {
        if (!node.paneTitle.isNullOrBlank()) return true
        if (!isWholeWidth && role == ScreenField.Role.BUTTON) return false
        val bounds = Rect().also(node::getBoundsInScreen)
        val heightDp = if (node.isHeading) LARGE_TITLE_DP else HEADER_DP
        return (bounds.top + bounds.bottom) / 2 < top + heightDp * pixelsPerDp
    }

    private companion object {
        const val HEADER_DP = 112
        const val LARGE_TITLE_DP = 240
    }
}

class SeenNode(val node: AccessibilityNodeInfo, private val window: FrontWindow) {
    fun stillSays(field: ScreenField): Boolean = node.refresh() && fieldOf(node, window) == field
}

class SeenNodes(val screen: ScreenSeen, private val nodes: List<SeenNode>, val scrollable: AccessibilityNodeInfo?) {
    fun nodeIfUnchanged(index: Int): AccessibilityNodeInfo? {
        val header = screen.fields.indices.filter { screen.fields[it].isInHeader }
        return nodes[index].node.takeIf { (screen.around(index) + header).all { nodes[it].stillSays(screen.fields[it]) } }
    }
}

private val NOTHING_TO_TELL = SeenNodes(ScreenSeen(emptySet(), emptyList()), emptyList(), null)
private const val MAX_NODES = 2000
private const val MAX_WORDS_CHARS = 4000
private val DIGIT_KEYBOARDS = setOf(InputType.TYPE_CLASS_NUMBER, InputType.TYPE_CLASS_PHONE)

fun readScreen(service: AccessibilityService, mayRead: String): SeenNodes {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) service.clearCache()
    val windows = service.windows.filter(::isInFront).map { window -> window to Rect().also(window::getBoundsInScreen) }
    val widest = windows.maxOfOrNull { (_, bounds) -> bounds.width() }
    val pixelsPerDp = service.resources.displayMetrics.density
    return seenIn(windows.map { (window, bounds) -> FrontWindow(window.root, window.title?.toString().orEmpty(), bounds.top, bounds.width() == widest, pixelsPerDp) }, mayRead)
}

fun seenIn(windows: List<FrontWindow>, mayRead: String): SeenNodes {
    val roots = windows.map { it.root ?: return NOTHING_TO_TELL }
    val packages = roots.map { it.packageName?.toString() ?: return NOTHING_TO_TELL }.toSet()
    if (packages != setOf(mayRead)) return SeenNodes(ScreenSeen(packages, emptyList()), emptyList(), null)
    val walk = NodeWalk()
    windows.zip(roots).forEach { (window, root) -> walk.visit(root, window, isInsideAButton = false) }
    return if (walk.hasMissedAPart) NOTHING_TO_TELL else walk.seen(packages, windows.filter { it.isWholeWidth }.joinToString(" ") { it.title })
}

private fun isInFront(window: AccessibilityWindowInfo): Boolean =
    isInFront(window.type, isInUse = window.isActive || window.isFocused, isASmallPicture = window.isInPictureInPictureMode)

fun isInFront(type: Int, isInUse: Boolean, isASmallPicture: Boolean): Boolean = when (type) {
    AccessibilityWindowInfo.TYPE_INPUT_METHOD, AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY -> false
    AccessibilityWindowInfo.TYPE_APPLICATION -> !isASmallPicture
    else -> isInUse
}

private class NodeWalk {
    private val fields = mutableListOf<ScreenField>()
    private val nodes = mutableListOf<SeenNode>()
    private var scrollable: AccessibilityNodeInfo? = null
    private var visited = 0
    private var isComplete = true
    var hasMissedAPart = false
        private set

    fun seen(packages: Set<String>, title: String) = SeenNodes(ScreenSeen(packages, fields, isComplete, title), nodes, scrollable)

    fun visit(node: AccessibilityNodeInfo, window: FrontWindow, isInsideAButton: Boolean) {
        if (++visited > MAX_NODES || fields.size >= ScreenList.MAX_FIELDS) {
            isComplete = false
            return
        }
        if (scrollable == null && node.isScrollable && node.isVisibleToUser) scrollable = node
        fieldOf(node, window, isInsideAButton)?.let {
            fields += it
            nodes += SeenNode(node, window)
            if (it.role == ScreenField.Role.BUTTON && maxOf(it.everythingItSays.length, it.alsoThere.length) > MAX_WORDS_CHARS) isComplete = false
        }
        for (index in 0 until node.childCount) {
            val child = node.getChild(index)
            if (child == null) hasMissedAPart = true else visit(child, window, isInsideAButton || node.isClickable)
        }
    }
}

fun fieldOf(node: AccessibilityNodeInfo, window: FrontWindow, isInsideAButton: Boolean = false): ScreenField? {
    if (!node.isVisibleToUser && !node.isPassword) return null
    val own = listOfNotNull(node.contentDescription, if (node.isEditable) node.hintText else node.text).map { it.toString() }.filter { it.isNotBlank() }
    val role = when {
        node.isPassword || node.isEditable -> ScreenField.Role.TEXT_BOX
        node.isClickable -> ScreenField.Role.BUTTON
        isInsideAButton || (own.isEmpty() && hiddenWords(node).isEmpty()) -> return null
        else -> ScreenField.Role.TEXT
    }
    val inside = if (role == ScreenField.Role.BUTTON) wordsInside(node, isListed = true) else emptyList()
    val unlisted = if (role == ScreenField.Role.BUTTON) wordsInside(node, isListed = false) else emptyList()
    val label = own.firstOrNull() ?: node.labeledBy?.text?.toString()?.takeIf { role == ScreenField.Role.TEXT_BOX } ?: inside.joinToString(", ")
    return ScreenField(
        role, label, (own + label + inside).distinct().joinToString(" "), node.viewIdResourceName.orEmpty(), node.isPassword, isSensitive(node), node.isEnabled,
        alsoThere = (hiddenWords(node) + unlisted).joinToString(" "), typed = if (node.isEditable && !node.isPassword) node.text?.toString().orEmpty() else "",
        takesOnlyDigits = (node.inputType and InputType.TYPE_MASK_CLASS) in DIGIT_KEYBOARDS, mostCharacters = maxOf(node.maxTextLength, 0),
        isInHeader = window.hasInHeader(node, role), isWritten = role != ScreenField.Role.TEXT_BOX && !isAPlainButton(node) && hasWrittenWords(node),
        isSelected = node.isSelected, isChecked = node.isChecked,
    )
}

private fun hiddenWords(node: AccessibilityNodeInfo): List<String> =
    listOfNotNull(node.tooltipText, node.error, node.paneTitle).map { it.toString() }.filter { it.isNotBlank() }

private fun isAPlainButton(node: AccessibilityNodeInfo): Boolean = node.className?.endsWith("Button") == true

private fun hasWrittenWords(node: AccessibilityNodeInfo): Boolean =
    !node.text.isNullOrBlank() || (0 until node.childCount).any { index -> node.getChild(index)?.let { !it.isPassword && !it.isEditable && hasWrittenWords(it) } == true }

private fun wordsInside(node: AccessibilityNodeInfo, isListed: Boolean): List<String> {
    val words = mutableListOf<String>()
    fun gather(parent: AccessibilityNodeInfo) {
        for (index in 0 until parent.childCount) {
            if (words.sumOf { it.length } > MAX_WORDS_CHARS) return
            val child = parent.getChild(index) ?: continue
            val mayBeListed = !child.isPassword && !child.isEditable && !isSensitive(child)
            val said = if (child.isPassword) emptyList() else listOfNotNull(child.contentDescription, child.text).map { it.toString() }
            val found = if (mayBeListed == isListed) said else emptyList()
            (if (isListed) found else found + hiddenWords(child)).filterTo(words) { it.isNotBlank() }
            gather(child)
        }
    }
    gather(node)
    return words.distinct()
}

private fun isSensitive(node: AccessibilityNodeInfo): Boolean =
    Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE && node.isAccessibilityDataSensitive
