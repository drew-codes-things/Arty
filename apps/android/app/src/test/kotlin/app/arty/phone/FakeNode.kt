package app.arty.phone

import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo

class FakeNode(
    var says: String? = null,
    private val described: String? = null,
    private val hint: String? = null,
    private val children: List<FakeNode?> = emptyList(),
    private val clickable: Boolean = false,
    private val editable: Boolean = false,
    private val password: Boolean = false,
    private val tooltip: String? = null,
    private val wrong: String? = null,
    private val pane: String? = null,
    private val kindOfInput: Int = 0,
    private val longest: Int = -1,
    private val selected: Boolean = false,
    private val checked: Boolean = false,
    private val heading: Boolean = false,
    private val kind: String = "android.view.View",
    private val rows: IntRange = 900..960,
    private val belongsTo: String = "org.example.notes",
    private val id: String? = null,
) : AccessibilityNodeInfo() {
    var isStillThere = true
    var hasBeenRead = false
        private set

    override fun getText(): CharSequence? = says.also { hasBeenRead = true }
    override fun getContentDescription(): CharSequence? = described
    override fun getHintText(): CharSequence? = hint
    override fun getTooltipText(): CharSequence? = tooltip
    override fun getError(): CharSequence? = wrong
    override fun getPaneTitle(): CharSequence? = pane
    override fun getChildCount(): Int = children.size
    override fun getChild(index: Int): AccessibilityNodeInfo? = children[index]
    override fun isClickable(): Boolean = clickable
    override fun isEditable(): Boolean = editable
    override fun isPassword(): Boolean = password
    override fun isVisibleToUser(): Boolean = true
    override fun isScrollable(): Boolean = false
    override fun isEnabled(): Boolean = true
    override fun isSelected(): Boolean = selected
    override fun isChecked(): Boolean = checked
    override fun isHeading(): Boolean = heading
    override fun getClassName(): CharSequence = kind
    override fun getInputType(): Int = kindOfInput
    override fun getMaxTextLength(): Int = longest
    override fun getPackageName(): CharSequence = belongsTo
    override fun getViewIdResourceName(): String? = id
    override fun getLabeledBy(): AccessibilityNodeInfo? = null
    override fun getBoundsInScreen(outBounds: Rect) {
        outBounds.top = rows.first
        outBounds.bottom = rows.last
    }

    override fun refresh(): Boolean = isStillThere
}
