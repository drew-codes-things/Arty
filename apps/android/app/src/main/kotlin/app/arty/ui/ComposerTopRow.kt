package app.arty.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import app.arty.core.ChatStats
import app.arty.core.ComposerNumbers

private val NumbersInset = 16.dp
private val NumbersGap = 12.dp
private val NumbersBelowSpace = 2.dp
private val RingSize = 16.dp
private val RingStroke = 2.5.dp
private val RingGap = 6.dp
private const val CONTEXT_WARN_PERCENT = 75
private const val CONTEXT_FULL_PERCENT = 90
private const val WHOLE_PERCENT = 100f
private const val WHOLE_TURN_DEGREES = 360f
private const val TOP_DEGREES = -90f

@Composable
internal fun ComposerTopRow(stats: ChatStats, options: @Composable () -> Unit, beside: @Composable () -> Unit) {
    val style = MaterialTheme.typography.labelSmall
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val widest = remember(measurer, style, density) {
        fun widthOf(text: String) = measurer.measure(text, style, maxLines = 1).size.width
        val ring = with(density) { (RingSize + RingGap).roundToPx() } + widthOf("${ComposerNumbers.WIDEST.contextUsed}%")
        ComposerNumbers.parts(ComposerNumbers.WIDEST).map(::widthOf) + ring
    }
    val lineHeight = with(density) { maxOf(style.lineHeight.toDp(), RingSize).roundToPx() }
    Layout(contents = listOf(options, beside, { ChatNumbers(stats) })) { (optionParts, besideParts, numberParts), constraints ->
        val width = constraints.maxWidth
        val loose = Constraints(maxWidth = width)
        val inset = NumbersInset.roundToPx()
        val gap = NumbersGap.roundToPx()
        val choices = optionParts.first().measure(loose)
        val button = besideParts.firstOrNull()?.measure(loose)
        val numbers = numberParts.map { it.measure(Constraints(maxWidth = (width - 2 * inset).coerceAtLeast(0))) }
        val buttonWidth = button?.width ?: 0
        val buttonHeight = button?.height ?: 0
        val sharesLine = choices.width + buttonWidth <= width
        val optionsHeight = if (sharesLine) maxOf(choices.height, buttonHeight) else choices.height + buttonHeight
        val leftover = width - choices.width - buttonWidth - 2 * inset
        val isBeside = sharesLine && leftover > 0 && ComposerNumbers.lineCount(ComposerNumbers.place(widest, gap, leftover)) == 1
        val room = if (isBeside) leftover else width - 2 * inset
        val spots = ComposerNumbers.place(numbers.map { it.width }, gap, room)
        val keptLines = ComposerNumbers.keptLines(ComposerNumbers.lineCount(spots), ComposerNumbers.lineCount(ComposerNumbers.place(widest, gap, room)))
        val belowHeight = if (isBeside) 0 else keptLines * lineHeight + NumbersBelowSpace.roundToPx()
        layout(width, maxOf(optionsHeight + belowHeight, if (isBeside) lineHeight else 0)) {
            val buttonTop = if (sharesLine) (optionsHeight - buttonHeight) / 2 else choices.height
            choices.placeRelative(0, if (sharesLine) (optionsHeight - choices.height) / 2 else 0)
            button?.placeRelative(if (sharesLine) width - buttonWidth else 0, buttonTop)
            val left = if (isBeside) choices.width + inset else inset
            val top = if (isBeside) (optionsHeight - lineHeight) / 2 else optionsHeight
            numbers.zip(spots).forEach { (number, spot) ->
                number.placeRelative(left + spot.x, top + spot.line * lineHeight + (lineHeight - number.height) / 2)
            }
        }
    }
}

@Composable
private fun ChatNumbers(stats: ChatStats) {
    if (stats.turns == 0) return
    ComposerNumbers.parts(stats).forEach {
        Text(it, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
    }
    stats.contextUsed?.let { ContextRing(it) }
}

@Composable
private fun ContextRing(used: Int) {
    val shade = when {
        used >= CONTEXT_FULL_PERCENT -> ArtyColors.Signal
        used >= CONTEXT_WARN_PERCENT -> ArtyColors.Caution
        else -> ArtyColors.TextDim
    }
    Row(Modifier.semantics(mergeDescendants = true) { contentDescription = "Context window $used% full" }, verticalAlignment = Alignment.CenterVertically) {
        Canvas(Modifier.size(RingSize)) {
            val line = Stroke(width = RingStroke.toPx(), cap = StrokeCap.Round)
            drawArc(ArtyColors.Line, 0f, WHOLE_TURN_DEGREES, useCenter = false, style = line)
            drawArc(shade, TOP_DEGREES, WHOLE_TURN_DEGREES * used / WHOLE_PERCENT, useCenter = false, style = line)
        }
        Spacer(Modifier.width(RingGap))
        Text("$used%", style = MaterialTheme.typography.labelSmall, color = shade)
    }
}
