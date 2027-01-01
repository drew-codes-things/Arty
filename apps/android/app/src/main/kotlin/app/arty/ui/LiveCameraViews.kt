package app.arty.ui

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import app.arty.ArtyViewModel
import app.arty.core.LiveCameraSign
import app.arty.core.LiveCameraWords
import app.arty.core.SignButton
import app.arty.phone.isCameraAllowed

private const val SIGN_FIXED_DP = 184f
private const val SIGN_WORDS_DP = 96f
private val SignPadding = 8.dp
private val TouchTarget = 48.dp

internal fun needsTwoRows(widthDp: Float, fontScale: Float): Boolean = widthDp < SIGN_FIXED_DP + SIGN_WORDS_DP * fontScale

@Composable
fun LiveSign(vm: ArtyViewModel) {
    val sign = vm.liveState.sign
    KeepOutOfRecentApps(isWatching = sign != null)
    if (sign == null) {
        if (vm.isSignRoomTaken) Spacer(Modifier.fillMaxWidth().height(with(LocalDensity.current) { vm.signRoom.emptyHeight.toDp() }))
        return
    }
    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        view.announceForAccessibility(LiveCameraWords.SPOKEN_START)
        onDispose { view.keepScreenOn = false }
    }
    BoxWithConstraints(
        Modifier.fillMaxWidth().onSizeChanged { vm.signRoom.measured(it.height) }.background(ArtyColors.SignalFill)
            .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
            .padding(horizontal = SignPadding, vertical = 4.dp)
            .semantics { paneTitle = LiveCameraWords.NAME },
    ) {
        if (needsTwoRows((maxWidth + SignPadding * 2).value, LocalDensity.current.fontScale)) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                SignRow { SignWords(vm, sign, Modifier.weight(1f)) }
                Row(Modifier.align(Alignment.End), horizontalArrangement = Arrangement.spacedBy(8.dp)) { SignButtons(vm, sign) }
            }
        } else {
            SignRow {
                SignWords(vm, sign, Modifier.weight(1f))
                SignButtons(vm, sign)
            }
        }
    }
}

@Composable
private fun SignRow(content: @Composable androidx.compose.foundation.layout.RowScope.() -> Unit) =
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp), Alignment.CenterVertically, content)

@Composable
private fun SignWords(vm: ArtyViewModel, sign: LiveCameraSign, modifier: Modifier) {
    Box(
        Modifier.size(width = 64.dp, height = 48.dp).clip(MaterialTheme.shapes.extraSmall).background(ArtyColors.Sunken)
            .semantics { contentDescription = "What the camera sees" },
    ) {
        vm.livePreview?.let { Image(it, contentDescription = null, contentScale = ContentScale.Fit, modifier = Modifier.matchParentSize()) }
    }
    Column(modifier.semantics(mergeDescendants = true) {}) {
        Text(LiveCameraWords.WATCHING, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold, color = ArtyColors.OnSignal)
        Text(sign.time, style = MaterialTheme.typography.bodyMedium, color = ArtyColors.OnSignal)
    }
}

@Composable
private fun SignButtons(vm: ArtyViewModel, sign: LiveCameraSign) = sign.buttons.forEach { button ->
    SignButtonView(button, onPress = { vm.live.press(button) })
}

@Composable
private fun SignButtonView(button: SignButton, onPress: () -> Unit) = when (button) {
    SignButton.Switch ->
        ArtyIconButton(onClick = onPress, modifier = Modifier.size(TouchTarget).border(1.dp, ArtyColors.OnSignal, CircleShape)) {
            Icon(ArtyIcons.Swap, "Use the other camera", tint = ArtyColors.OnSignal, modifier = Modifier.size(20.dp))
        }
    SignButton.Stop -> Button(
        onClick = onPress,
        colors = ButtonDefaults.buttonColors(containerColor = ArtyColors.OnSignal, contentColor = ArtyColors.SignalFill),
        contentPadding = PaddingValues(horizontal = 16.dp),
        modifier = Modifier.heightIn(min = TouchTarget),
    ) { Text("Stop", fontWeight = FontWeight.SemiBold, maxLines = 1, softWrap = false) }
}

internal fun staysHidden(isWatching: Boolean, isFocused: Boolean, isHiddenNow: Boolean): Boolean = isWatching || (isHiddenNow && !isFocused)

@Composable
private fun KeepOutOfRecentApps(isWatching: Boolean) {
    val isFocused = LocalWindowInfo.current.isWindowFocused
    var isHidden by remember { mutableStateOf(false) }
    LaunchedEffect(isWatching, isFocused) { isHidden = staysHidden(isWatching, isFocused, isHidden) }
    if (isWatching || isHidden) HiddenFromScreenshots()
}

@Composable
fun LiveQuestion(vm: ArtyViewModel) {
    val context = LocalContext.current
    val askAndroid = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        vm.live.permissionAnswered(isCameraAllowed(context))
    }
    val lines = vm.liveState.question ?: return
    ArtyDialog(
        onDismissRequest = vm.live::refuse,
        title = { Text(LiveCameraWords.TITLE, style = MaterialTheme.typography.titleLarge) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                lines.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
            }
        },
        confirmButton = { ArtyTextButton(LiveCameraWords.YES, onClick = { if (vm.live.agree()) askAndroid.launch(arrayOf(Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO)) }) },
        dismissButton = { ArtyTextButton(LiveCameraWords.NO, onClick = vm.live::refuse, colour = ArtyColors.TextDim) },
    )
}

@Composable
fun PhotoPermission(onAnswer: (isAllowed: Boolean) -> Unit, onDismiss: () -> Unit) {
    val askAndroid = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission(), onAnswer)
    ArtyDialog(
        onDismissRequest = onDismiss,
        text = { Text(LiveCameraWords.PHOTO_PERMISSION, style = MaterialTheme.typography.bodyMedium) },
        confirmButton = { ArtyTextButton("Continue", onClick = { askAndroid.launch(Manifest.permission.CAMERA) }) },
        dismissButton = { ArtyTextButton(LiveCameraWords.NO, onClick = onDismiss, colour = ArtyColors.TextDim) },
    )
}

@Composable
fun LiveButton(vm: ArtyViewModel) {
    if (!vm.isLiveOffered) return
    ArtyOutlinedButton(onClick = vm::startLive, enabled = vm.canWatch && vm.liveState.sign == null, modifier = Modifier.heightIn(min = TouchTarget).padding(horizontal = 8.dp)) {
        Box(Modifier.size(8.dp).background(ArtyColors.Signal, CircleShape))
        Text("Live", Modifier.padding(start = 6.dp), maxLines = 1, softWrap = false)
    }
}

@Composable
fun LiveNote(vm: ArtyViewModel) {
    if (!vm.isLiveOffered || vm.canWatch) return
    Text(
        LiveCameraWords.MODEL_CANT_SEE,
        style = MaterialTheme.typography.labelMedium,
        color = ArtyColors.TextDim,
        modifier = Modifier.padding(horizontal = 16.dp).semantics { liveRegion = LiveRegionMode.Polite },
    )
}
