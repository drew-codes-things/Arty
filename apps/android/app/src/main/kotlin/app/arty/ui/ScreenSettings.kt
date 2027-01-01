package app.arty.ui

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import app.arty.core.ScreenRules
import app.arty.phone.AppChoice
import app.arty.phone.ScreenService
import app.arty.phone.ScreenSwitch
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

private val WHAT_IT_CAN_DO = listOf(
    "When nothing else can do what you ask, Arty can work another app on this phone the way you would: open it, press buttons, type, scroll and go back.",
    "What it can see: the words, buttons and text boxes on that app's screen. They are sent to your own Arty as a short list. Never pictures, and never what is in a password field.",
    "When: only after you press Allow on a card on this phone that names the app, every step and the exact words to be typed. Other steps need a new card.",
    "A card works only the screen it was made from, once and for five minutes. If another chat, note or list is open by then, or something on the screen has changed, nothing is pressed.",
    "While it runs, a notice with Stop is on the screen. It also ends when the screen goes off, the phone locks, a call comes in, another app comes to the front, or nothing moves on for a minute.",
    "Where: only in the apps you tick below. None is ticked at first, and only you can tick one, here on this phone. In any other app Arty reads nothing and presses nothing.",
    "Never, also in a ticked app: a screen that asks for a password, PIN, code, card number or recovery phrase, or that is about paying, ordering, booking, subscribing or sending money. " +
        "Arty then stops and asks you to do that step. It goes by the words on the screen, so it stops too often rather than too seldom, but it can still miss one. On a screen that shows an amount of money it only reads and scrolls.",
    "Left out, as they can't be ticked: apps for money, insurance, government, identity, passwords and codes, private vaults, terminals, remote control, VPN, device management, app stores, Android's settings and Arty itself.",
    "Android can't tell Arty that an app protects its screen from screenshots, so that alone doesn't stop it.",
)

fun androidSettingNote(isOn: Boolean, isConnected: Boolean): String = when {
    !isOn -> "Off. Arty can't see or press anything."
    isConnected -> "On, here and in Android's accessibility settings."
    else -> "Not working yet: also turn on \"Arty: work other apps\" in Android's accessibility settings."
}

@Composable
fun ScreenSwitchScreen() {
    val context = LocalContext.current
    var isOn by remember { mutableStateOf(ScreenSwitch.isOn(context)) }
    var isConnected by remember { mutableStateOf(ScreenService.isConnected) }
    var choices by remember { mutableStateOf<List<AppChoice>?>(null) }
    var askingAbout by remember { mutableStateOf<AppChoice?>(null) }
    LaunchedEffect(Unit) { choices = withContext(Dispatchers.IO) { ScreenSwitch.choices(context) } }

    fun tick(choice: AppChoice, isTicked: Boolean) {
        ScreenSwitch.setTicked(context, choice, isTicked)
        choices = choices?.map { if (it.app == choice.app) it.copy(isTicked = isTicked) else it }
    }

    LifecycleResumeEffect(Unit) {
        isConnected = ScreenService.isConnected
        onPauseOrDispose { }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Work other apps", style = MaterialTheme.typography.titleLarge)
        WHAT_IT_CAN_DO.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("Let Arty work other apps", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
            Switch(checked = isOn, onCheckedChange = { checked ->
                isOn = checked
                ScreenSwitch.setOn(context, checked)
            })
        }
        Text(androidSettingNote(isOn, isConnected), style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim)
        if (isOn) {
            ArtyOutlinedButton(onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }) { Text("Open Android's accessibility settings") }
        }
        Text("Apps Arty may work", style = MaterialTheme.typography.titleMedium)
        choices?.forEach { choice ->
            val change = { isTicked: Boolean -> if (isTicked && choice.isABrowser) askingAbout = choice else tick(choice, isTicked) }
            Row(Modifier.fillMaxWidth().toggleable(choice.isTicked, role = Role.Checkbox, onValueChange = change), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = choice.isTicked, onCheckedChange = null, modifier = Modifier.padding(12.dp))
                Text(choice.app.label, style = MaterialTheme.typography.bodyLarge)
            }
        } ?: Text("Looking for the apps on this phone...", style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim)
    }
    askingAbout?.let { choice ->
        ArtyDialog(
            onDismissRequest = { askingAbout = null },
            title = { Text("Let Arty work ${choice.app.label}?") },
            text = { Text(ScreenRules.BROWSER_WARNING) },
            confirmButton = {
                ArtyTextButton("Tick it anyway", onClick = {
                    tick(choice, true)
                    askingAbout = null
                })
            },
            dismissButton = { ArtyTextButton("Cancel", onClick = { askingAbout = null }, colour = ArtyColors.TextDim) },
        )
    }
}
