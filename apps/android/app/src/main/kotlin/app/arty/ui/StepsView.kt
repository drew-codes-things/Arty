package app.arty.ui

import android.content.ActivityNotFoundException
import android.os.SystemClock
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.UriHandler
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import app.arty.core.DiffTone
import app.arty.core.RemoteWords
import app.arty.core.ReplySteps
import app.arty.core.ShellColours
import app.arty.core.ShellTone
import app.arty.core.StepCall
import app.arty.core.StepOpened
import app.arty.core.StepPage
import app.arty.core.StepRow
import app.arty.core.StepState
import app.arty.core.StepText
import app.arty.core.TextLook
import kotlinx.coroutines.delay
import kotlin.math.abs

private val TOUCH_HEIGHT = 48.dp
private val DOT_SIZE = 5.dp
private val DOT_GAP = 4.dp
private const val DOTS = 3
private const val DOTS_ROUND_MS = 1_200
private const val OPEN_TURN = 90f
private const val MS_PER_SECOND = 1_000L
private const val TICK_MS = 500L
private const val NOT_KEPT = "Arty no longer keeps the details of this step"
private const val NOT_LOADED = "Couldn't load this step"
private val LineShape = RoundedCornerShape(ArtyRadius.Small)
private val MonoStyle = TextStyle(fontFamily = PlexMono, fontSize = 12.sp, lineHeight = 17.sp)

@Stable
internal class Unfolded(shown: List<String> = emptyList()) {
    var keys by mutableStateOf(shown.toSet())
        private set

    operator fun contains(key: String): Boolean = key in keys

    fun turn(key: String) {
        keys = if (key in keys) keys - key else keys + key
    }

    companion object {
        val Saver = listSaver<Unfolded, String>(save = { it.keys.toList() }, restore = { Unfolded(it) })
    }
}

@Composable
internal fun rememberUnfolded(owner: String): Unfolded = rememberSaveable(owner, saver = Unfolded.Saver) { Unfolded() }

@Composable
internal fun WorkingStepsLine(label: String, since: Long?, isOpen: Boolean, onClick: (() -> Unit)?) {
    StepsLine(label, isOpen, onClick, Modifier.semantics { liveRegion = LiveRegionMode.Polite }, sign = { MovingSign(Modifier.padding(end = 10.dp)) }) {
        since?.let { start ->
            Text(ReplySteps.durationLabel(elapsedSeconds(start) * MS_PER_SECOND), style = MaterialTheme.typography.labelLarge, color = ArtyColors.TextFaint,
                maxLines = 1, modifier = Modifier.padding(start = 8.dp).clearAndSetSemantics {})
        }
    }
}

@Composable
private fun elapsedSeconds(since: Long): Long {
    var elapsed by remember(since) { mutableLongStateOf((SystemClock.elapsedRealtime() - since) / MS_PER_SECOND) }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(since, owner) {
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                elapsed = (SystemClock.elapsedRealtime() - since) / MS_PER_SECOND
                delay(TICK_MS)
            }
        }
    }
    return elapsed
}

@Composable
internal fun StepsLine(
    words: String, isOpen: Boolean, onClick: (() -> Unit)?, modifier: Modifier = Modifier,
    sign: @Composable () -> Unit = {}, seconds: @Composable () -> Unit = {},
) {
    Row(modifier.opensOnATap(isOpen, "the steps", onClick).padding(end = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        sign()
        Text(words, style = MaterialTheme.typography.labelLarge, color = ArtyColors.TextDim, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f, fill = false))
        seconds()
        if (onClick != null) Arrow(isOpen)
    }
}

private fun Modifier.opensOnATap(isOpen: Boolean, what: String, onClick: (() -> Unit)?, state: String? = null): Modifier {
    val spoken = listOfNotNull(state, if (onClick == null) null else if (isOpen) "Expanded" else "Collapsed").joinToString(", ")
    val tap = if (onClick == null) Modifier else Modifier.clip(LineShape)
        .clickable(onClickLabel = if (isOpen) "Hide $what" else "Show $what", role = Role.Button, onClick = onClick)
    return heightIn(min = TOUCH_HEIGHT).then(tap).semantics(mergeDescendants = true) { if (spoken.isNotEmpty()) stateDescription = spoken }
}

@Composable
private fun Arrow(isOpen: Boolean) {
    Icon(ArtyIcons.Chevron, contentDescription = null, tint = ArtyColors.TextFaint,
        modifier = Modifier.padding(start = 4.dp).size(16.dp).rotate(if (isOpen) OPEN_TURN else 0f))
}

@Composable
internal fun MovingSign(modifier: Modifier = Modifier) {
    val place = if (LocalReducedMotion.current) remember { mutableFloatStateOf(0f) } else movingPlace()
    Spacer(modifier.size(DOT_SIZE * DOTS + DOT_GAP * (DOTS - 1), DOT_SIZE).drawBehind {
        repeat(DOTS) { dot ->
            val away = abs(place.value - dot)
            val light = (1f - minOf(away, DOTS - away)).coerceAtLeast(0f)
            val x = (DOT_SIZE * dot + DOT_GAP * dot + DOT_SIZE / 2).toPx()
            drawCircle(lerp(ArtyColors.LineStrong, ArtyColors.Signal, light), DOT_SIZE.toPx() / 2, Offset(x, size.height / 2))
        }
    })
}

@Composable
private fun movingPlace(): State<Float> = rememberInfiniteTransition(label = "working")
    .animateFloat(0f, DOTS.toFloat(), infiniteRepeatable(tween(DOTS_ROUND_MS, easing = LinearEasing)), label = "place")

@Composable
internal fun StepsList(
    rows: List<StepRow>, owner: String, unfolded: Unfolded, note: String? = null, onRetry: (StepRow) -> Unit = {},
    opened: @Composable (StepRow) -> StepOpened?,
) {
    val shape = MaterialTheme.shapes.small
    Column(Modifier.fillMaxWidth().padding(start = 12.dp, bottom = 8.dp).clip(shape).border(1.dp, ArtyColors.Line, shape)) {
        rows.forEachIndexed { index, row ->
            val place = "$owner/${row.key}"
            key(row.key) {
                if (index > 0) HorizontalDivider(color = ArtyColors.Line)
                StepWords(row, isOpen = place in unfolded, onClick = if (row.opens) ({ unfolded.turn(place) }) else null)
                if (row.opens && place in unfolded) {
                    Column(Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (row.hasDetails) opened(row)?.let { Opened(it, place, unfolded, onRetry = { onRetry(row) }) }
                        Pages(row.pages)
                    }
                }
            }
        }
        if (note != null) {
            HorizontalDivider(color = ArtyColors.Line)
            PlainLine(note, Modifier.padding(horizontal = 12.dp, vertical = 8.dp))
        }
    }
}

private fun spokenState(state: StepState): String? = when (state) {
    StepState.FAILED -> "Failed"
    StepState.WAITING -> "Waiting for you"
    StepState.RUNNING -> "In progress"
    StepState.DONE -> null
}

private fun colourOf(state: StepState): Color = when (state) {
    StepState.FAILED -> ArtyColors.SignalText
    StepState.WAITING -> ArtyColors.Caution
    StepState.RUNNING, StepState.DONE -> ArtyColors.Text
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun StepWords(row: StepRow, isOpen: Boolean, onClick: (() -> Unit)?) {
    Row(
        Modifier.fillMaxWidth().opensOnATap(isOpen, "this step", onClick, spokenState(row.state)).padding(horizontal = 12.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f, fill = false)) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(row.label, style = MaterialTheme.typography.bodyMedium, color = colourOf(row.state))
                if (row.note.isNotEmpty()) {
                    Text(row.note, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextFaint,
                        modifier = Modifier.align(Alignment.CenterVertically))
                }
            }
            if (row.detail.isNotEmpty()) Text(row.detail, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim)
        }
        if (onClick != null) Arrow(isOpen)
    }
}

@Composable
private fun Opened(opened: StepOpened, place: String, unfolded: Unfolded, onRetry: () -> Unit) {
    when (opened) {
        StepOpened.Loading -> PlainLine("Loading", Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        StepOpened.NotKept -> PlainLine(NOT_KEPT, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        StepOpened.NotLoaded -> Column {
            PlainLine(NOT_LOADED, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            ArtyTextButton("Try again", onClick = onRetry, modifier = Modifier.heightIn(min = TOUCH_HEIGHT))
        }
        is StepOpened.Shown -> opened.calls.forEachIndexed { index, call ->
            if (opened.calls.size > 1) Text(call.sentence, style = MaterialTheme.typography.bodySmall, color = colourOf(call.state))
            Call(call, "$place/$index", unfolded)
        }
    }
}

@Composable
private fun Call(call: StepCall, place: String, unfolded: Unfolded) {
    val shape = MaterialTheme.shapes.extraSmall
    call.asked?.let {
        MonoText(it, "What was asked", "$place/asked", unfolded,
            Modifier.fillMaxWidth().clip(shape).background(ArtyColors.Sunken).border(1.dp, ArtyColors.Line, shape).padding(horizontal = 10.dp, vertical = 8.dp))
    }
    val cameBack = call.cameBack
    if (cameBack == null || cameBack.text.isEmpty()) PlainLine(call.nothingBackLine)
    else MonoText(cameBack, "What came back", "$place/back", unfolded, Modifier.fillMaxWidth().padding(horizontal = 2.dp))
}

@Composable
private fun PlainLine(words: String, modifier: Modifier = Modifier) {
    Text(words, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim, modifier = modifier)
}

@Composable
private fun MonoText(text: StepText, spokenName: String, place: String, unfolded: Unfolded, modifier: Modifier) {
    val short = remember(text) { text.shortened() }
    val isWhole = place in unfolded || short.showAll == null
    val shown = if (isWhole) text.text else short.text
    Column(modifier) {
        Text(remember(shown, text.look) { coloured(shown, text.look) }, style = MonoStyle, color = ArtyColors.TextDim,
            modifier = Modifier.semantics { stateDescription = spokenName })
        short.showAll?.let { showAll ->
            Row(Modifier.fillMaxWidth().heightIn(min = TOUCH_HEIGHT).clickable(role = Role.Button) { unfolded.turn(place) }, verticalAlignment = Alignment.CenterVertically) {
                Text(if (isWhole) "Show less" else showAll, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Text)
            }
        }
        text.hiddenNote?.let { PlainLine(it, Modifier.padding(top = 4.dp)) }
        text.leftOutNote?.let { PlainLine(it, Modifier.padding(top = 4.dp)) }
    }
}

internal fun coloured(text: String, look: TextLook): AnnotatedString = when (look) {
    TextLook.PLAIN -> AnnotatedString(text)
    TextLook.CHANGES -> colouredChanges(text)
    TextLook.COMMAND -> buildAnnotatedString {
        withStyle(SpanStyle(color = ArtyColors.TextFaint)) { append("$ ") }
        ShellColours.parts(text).forEach { part -> withStyle(SpanStyle(color = colourOf(part.tone))) { append(part.text) } }
    }
}

private fun colouredChanges(text: String): AnnotatedString = buildAnnotatedString {
    text.lines().forEachIndexed { index, line ->
        if (index > 0) append("\n")
        when (RemoteWords.diffTone(line)) {
            DiffTone.Added -> withStyle(SpanStyle(color = ArtyColors.Added)) { append(line) }
            DiffTone.Removed -> withStyle(SpanStyle(color = ArtyColors.Caution)) { append(line) }
            DiffTone.Marker -> withStyle(SpanStyle(color = ArtyColors.TextFaint)) { append(line) }
            DiffTone.Plain -> append(line)
        }
    }
}

private fun colourOf(tone: ShellTone): Color = when (tone) {
    ShellTone.PLAIN -> ArtyColors.Text
    ShellTone.PROGRAM -> ArtyColors.Added
    ShellTone.QUOTED -> ArtyColors.Caution
    ShellTone.VARIABLE -> ArtyColors.SignalText
    ShellTone.QUIET -> ArtyColors.TextFaint
}

private fun openPage(browser: UriHandler, url: String) {
    try {
        browser.openUri(url)
    } catch (error: ActivityNotFoundException) {
        return
    } catch (error: IllegalArgumentException) {
        return
    }
}

@Composable
private fun Pages(pages: List<StepPage>) {
    val browser = LocalUriHandler.current
    pages.forEach { page -> PageCard(page) { openPage(browser, it) } }
}

@Composable
private fun PageCard(page: StepPage, onOpen: (String) -> Unit) {
    val url = page.url
    val tap = if (url == null) Modifier else Modifier.clickable(onClickLabel = "Open page", role = Role.Button) { onOpen(url) }
    Column(
        Modifier.fillMaxWidth().clip(MaterialTheme.shapes.small).background(ArtyColors.FillHover)
            .then(tap).heightIn(min = TOUCH_HEIGHT).padding(horizontal = 12.dp, vertical = 6.dp)
            .semantics(mergeDescendants = true) {},
        verticalArrangement = Arrangement.Center,
    ) {
        Text(page.title, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Text)
        if (page.site.isNotEmpty() && page.site != page.title) {
            Text(page.site, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
        }
    }
}
