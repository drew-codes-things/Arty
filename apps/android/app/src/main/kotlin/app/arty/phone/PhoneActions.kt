package app.arty.phone

import android.Manifest
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.telephony.SmsManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContract
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import app.arty.core.HiddenText
import app.arty.core.PhoneAction
import app.arty.core.ScreenPlan
import app.arty.core.ScreenReading
import app.arty.core.ScreenReadings
import app.arty.ui.ArtyButton
import app.arty.ui.ArtyColors
import app.arty.ui.ArtyDialog
import app.arty.ui.ArtyTextButton
import app.arty.ui.HeldQuestion
import app.arty.ui.LocalIsCameraOn
import app.arty.ui.rememberAnswerHold

data class Contact(val name: String, val number: String) {
    val shown: String get() = "$name ($number)"
}

data class InstalledApp(val label: String, val packageName: String)

private const val MAX_CHOICES = 5
private const val MIN_NUMBER_DIGITS = 5
private val NOTE_ROOM = 88.sp

/** The contacts matching [who], best first: exact name, then names starting with it, then the rest. */
fun findContacts(context: Context, who: String): List<Contact> {
    if (ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) != PackageManager.PERMISSION_GRANTED) return emptyList()
    val uri = Uri.withAppendedPath(ContactsContract.CommonDataKinds.Phone.CONTENT_FILTER_URI, Uri.encode(who))
    val columns = arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER,
        ContactsContract.CommonDataKinds.Phone.IS_SUPER_PRIMARY)
    val found = mutableListOf<Triple<Contact, Int, Boolean>>()
    context.contentResolver.query(uri, columns, null, null, null)?.use { cursor ->
        while (cursor.moveToNext()) {
            val name = cursor.getString(0) ?: continue
            val number = cursor.getString(1) ?: continue
            val rank = when {
                name.equals(who, ignoreCase = true) -> 0
                name.startsWith(who, ignoreCase = true) -> 1
                else -> 2
            }
            found += Triple(Contact(name, number), rank, cursor.getInt(2) == 1)
        }
    }
    // One number per person: their main one if set.
    return found.sortedWith(compareBy({ it.second }, { !it.third }))
        .distinctBy { it.first.name }
        .map { it.first }
        .take(MAX_CHOICES)
}

fun looksLikeNumber(who: String) = who.count { it.isDigit() } >= MIN_NUMBER_DIGITS

/** Opens the dialler or the messaging app, filled in and waiting for the user. Returns false if no app can. */
fun open(context: Context, action: PhoneAction, number: String): Boolean {
    val intent = if (action.kind == PhoneAction.CALL) {
        Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + Uri.encode(number)))
    } else {
        Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(number))).putExtra("sms_body", action.body)
    }
    return startedOk(context, intent)
}

private fun startedOk(context: Context, intent: Intent): Boolean = try {
    context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    true
} catch (error: ActivityNotFoundException) {
    false
}

class PickPhoneNumber : ActivityResultContract<Unit, Uri?>() {
    override fun createIntent(context: Context, input: Unit): Intent =
        Intent(Intent.ACTION_PICK).setType(ContactsContract.CommonDataKinds.Phone.CONTENT_TYPE)

    override fun parseResult(resultCode: Int, intent: Intent?): Uri? = intent?.data?.takeIf { resultCode == Activity.RESULT_OK }
}

private fun pickedContact(context: Context, picked: Uri): Contact? {
    val columns = arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER)
    return context.contentResolver.query(picked, columns, null, null, null)?.use { cursor ->
        if (!cursor.moveToFirst()) return@use null
        val number = cursor.getString(1) ?: return@use null
        Contact(cursor.getString(0) ?: number, number)
    }
}

private fun smsManager(context: Context): SmsManager =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) context.getSystemService(SmsManager::class.java)
    else @Suppress("DEPRECATION") SmsManager.getDefault()

private fun sendText(context: Context, to: Contact, body: String) {
    val sms = smsManager(context)
    val parts = sms.divideMessage(body)
    if (parts.size > 1) sms.sendMultipartTextMessage(to.number, null, parts, null, null)
    else sms.sendTextMessage(to.number, null, body, null, null)
}

private fun canSendTexts(context: Context): Boolean =
    ContextCompat.checkSelfPermission(context, Manifest.permission.SEND_SMS) == PackageManager.PERMISSION_GRANTED

private fun setAlarm(context: Context, action: PhoneAction): Boolean = startedOk(context,
    Intent(AlarmClock.ACTION_SET_ALARM).putExtra(AlarmClock.EXTRA_HOUR, action.hour).putExtra(AlarmClock.EXTRA_MINUTES, action.minute)
        .putExtra(AlarmClock.EXTRA_MESSAGE, action.label).putExtra(AlarmClock.EXTRA_SKIP_UI, true))

private fun startTimer(context: Context, action: PhoneAction): Boolean = startedOk(context,
    Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH, action.seconds)
        .putExtra(AlarmClock.EXTRA_MESSAGE, action.label).putExtra(AlarmClock.EXTRA_SKIP_UI, true))

fun launchableApps(context: Context): List<InstalledApp> {
    val manager = context.packageManager
    val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
    return manager.queryIntentActivities(launcher, 0)
        .map { InstalledApp(it.loadLabel(manager).toString(), it.activityInfo.packageName) }
        .filter { it.packageName != context.packageName }
}

private fun openApp(context: Context, app: InstalledApp): Boolean {
    val launch = context.packageManager.getLaunchIntentForPackage(app.packageName) ?: return false
    return startedOk(context, launch)
}

class ScreenCards(val readingOf: (ScreenPlan) -> ScreenReading?, val allow: suspend (ScreenPlan, InstalledApp, () -> Boolean) -> Unit, val lookAgain: (ScreenPlan) -> Unit)

@Composable
fun PhoneActionHandler(requests: PhoneRequests, onNotice: (String) -> Unit, screenCards: ScreenCards) {
    val context = LocalContext.current
    val isCameraOn by rememberUpdatedState(LocalIsCameraOn.current)
    val tell by rememberUpdatedState(onNotice)
    val scope = rememberCoroutineScope()
    lateinit var desk: PhoneDesk
    val askForContacts = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted -> desk.contactsAnswered(granted) }
    desk = remember(requests, context) {
        PhoneDesk(requests, object : PhoneWays {
            override fun mayReadContacts() = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED
            override fun isCameraOn() = isCameraOn
            override fun askForContacts() = askForContacts.launch(Manifest.permission.READ_CONTACTS)
            override fun find(who: String) = findContacts(context, who)
            override fun open(action: PhoneAction, number: String) = open(context, action, number)
            override fun say(notice: String) = tell(notice)
        }, scope)
    }
    LaunchedEffect(requests.request) { desk.start() }

    requests.card?.let { asked -> AllowCardDialog(asked, requests.note, onDone = requests::cardDone, onNotice = onNotice, screenCards = screenCards) }

    if (desk.choices.isNotEmpty()) {
        ArtyDialog(
            onDismissRequest = desk::putAway,
            title = { Text("Call who?") },
            text = {
                Column {
                    desk.choices.forEach { contact ->
                        Text(
                            HiddenText.marked("${contact.name}  ·  ${contact.number}"),
                            Modifier.fillMaxWidth().clickable { desk.choose(contact) }.padding(vertical = 12.dp),
                        )
                    }
                    NotStarted(requests.note)
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = desk::putAway) { Text("Cancel") } },
        )
    }
}

@Composable
private fun NotStarted(note: String?) {
    Box(Modifier.fillMaxWidth().height(with(LocalDensity.current) { NOTE_ROOM.toDp() })) {
        if (note != null) Text(note, Modifier.semantics { liveRegion = LiveRegionMode.Polite }, color = ArtyColors.SignalText, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun Choice(label: String, chosen: Boolean, onChoose: () -> Unit) {
    Text(
        (if (chosen) "● " else "○ ") + HiddenText.marked(label),
        Modifier.fillMaxWidth().clickable(onClick = onChoose).padding(vertical = 10.dp),
        color = if (chosen) ArtyColors.SignalText else ArtyColors.Text,
    )
}

@Composable
private fun AllowCardDialog(asked: AllowRequest, notStarted: String?, onDone: () -> Unit, onNotice: (String) -> Unit, screenCards: ScreenCards) {
    val context = LocalContext.current
    val action = asked.action
    val contact = asked.contact
    val hold = rememberAnswerHold(asked)
    var contacts by remember(asked) { mutableStateOf(emptyList<Contact>()) }
    LaunchedEffect(asked) { if (action.kind == PhoneAction.TEXT) contacts = inTime(emptyList(), CONTACTS_LIMIT_MS) { findContacts(context, action.who) } }
    val card = remember(asked) {
        ScreenCard(action, action.screen?.let(screenCards.readingOf), object : CardQuestions {
            override fun installed() = launchableApps(context)
            override fun whyNot(app: InstalledApp?) = ScreenSwitch.whyNot(context, app?.let { ScreenSwitch.factsOf(context, it) })
        }, chosenBefore = asked.app)
    }
    DisposableEffect(card) { onDispose(card::close) }
    LaunchedEffect(card) { card.findApps() }
    LaunchedEffect(card, card.app) { card.check() }
    LaunchedEffect(card, card.starting) {
        val app = card.starting ?: return@LaunchedEffect
        screenCards.allow(action.screen ?: return@LaunchedEffect, app, card::isOpen)
        if (card.isOpen) onDone()
    }

    fun close() {
        card.close()
        onDone()
    }

    val pickContact = rememberLauncherForActivityResult(PickPhoneNumber()) { picked ->
        picked?.let { pickedContact(context, it) }?.let { asked.contact = it }
    }

    fun sendOrHandOver(to: Contact) {
        if (canSendTexts(context)) {
            sendText(context, to, action.body)
            onNotice("Sending your text to ${to.name}.")
        } else if (open(context, action, to.number)) {
            onNotice("Arty can't send texts itself on this phone, so Messages is open with it filled in. Press send there.")
        } else {
            onNotice("There's no app on this phone for texts.")
        }
    }

    val askToSend = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        asked.contact?.let(::sendOrHandOver)
        onDone()
    }

    fun allow() {
        when (action.kind) {
            PhoneAction.TEXT -> {
                val to = contact ?: return
                if (action.body.isEmpty()) {
                    if (!open(context, action, to.number)) onNotice("There's no app on this phone for texts.")
                } else if (!canSendTexts(context)) {
                    askToSend.launch(Manifest.permission.SEND_SMS)
                    return
                } else {
                    sendOrHandOver(to)
                }
            }
            PhoneAction.ALARM -> onNotice(if (setAlarm(context, action)) "Alarm set for ${action.clockTime()}." else "No clock app on this phone takes alarms.")
            PhoneAction.TIMER -> onNotice(
                if (startTimer(context, action)) "Timer started for ${PhoneAction.timerWords(action.seconds)}." else "No clock app on this phone takes timers.",
            )
            PhoneAction.APP -> card.app?.let { if (!openApp(context, it)) onNotice("${it.label} couldn't be opened.") }
            PhoneAction.SCREEN -> return card.allow()
        }
        onDone()
    }

    val app = card.app
    val words = (action.screen?.card(app?.label, card.whatIsOpen.orEmpty(), card.reading?.screen) ?: action.card(contact?.shown ?: app?.label)).marked()
    val scroll = rememberScrollState()
    var hasSeenTheEnd by remember(asked) { mutableStateOf(false) }
    LaunchedEffect(asked, hold.ready, scroll.canScrollForward) { if (hold.ready && !scroll.canScrollForward) hasSeenTheEnd = true }
    val canAllow = hold.ready && when (action.kind) {
        PhoneAction.TEXT -> contact != null
        PhoneAction.APP -> card.app != null
        PhoneAction.SCREEN -> card.mayBeAllowed && hasSeenTheEnd
        else -> true
    }
    ArtyDialog(
        onDismissRequest = ::close,
        scroll = scroll,
        title = { Text(words.title) },
        text = {
            HeldQuestion(hold) {
                Column {
                    words.lines.forEach { Text(it, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium) }
                    if (action.kind == PhoneAction.TEXT) {
                        contacts.forEach { found -> Choice(found.shown, contact == found) { asked.contact = found } }
                        ArtyTextButton("Pick from contacts", onClick = { pickContact.launch(Unit) })
                    }
                    if (card.wantedApp.isNotEmpty()) {
                        card.note?.let { Text(it, color = ArtyColors.SignalText) }
                        if (card.apps?.isEmpty() == true) Text("No app called ${card.wantedApp} on this phone.", color = ArtyColors.SignalText)
                        card.apps?.forEach { found -> Choice(found.label, card.app == found) { card.choose(found).also { asked.app = card.app } } }
                    }
                    NotStarted(notStarted)
                }
            }
        },
        confirmButton = {
            if (card.isOutOfDate) {
                ArtyButton(onClick = { action.screen?.let(screenCards.lookAgain); onDone() }, enabled = hold.ready) { Text(ScreenReadings.LOOK_AGAIN) }
            } else {
                ArtyButton(onClick = ::allow, enabled = canAllow) { Text(words.allow) }
            }
        },
        dismissButton = { ArtyTextButton("Cancel", onClick = ::close, colour = ArtyColors.TextDim) },
    )
}
