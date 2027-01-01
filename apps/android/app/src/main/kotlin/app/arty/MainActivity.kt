package app.arty

import android.content.ActivityNotFoundException
import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import app.arty.notify.Announcements
import app.arty.notify.CheckInCalls
import app.arty.notify.LiveConnection
import app.arty.wake.HeyArty
import app.arty.widget.ArtyWidget
import android.net.Uri
import androidx.core.content.IntentCompat
import android.os.Bundle
import android.view.ActionMode
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.CompositionLocalProvider
import androidx.activity.SystemBarStyle
import androidx.activity.enableEdgeToEdge
import android.graphics.Color
import androidx.activity.viewModels
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.activity.compose.BackHandler
import androidx.compose.animation.Crossfade
import androidx.compose.foundation.LocalIndication
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.compose.ui.graphics.vector.ImageVector
import app.arty.ui.ArtyColors
import app.arty.ui.ArtyIcons
import app.arty.phone.LiveFront
import app.arty.phone.PhoneActionHandler
import app.arty.phone.ScreenCards
import app.arty.ui.ArtyTheme
import app.arty.ui.LocalArtyMedia
import app.arty.ui.CallScreen
import app.arty.core.HeyArtyWords
import app.arty.lectures.LectureRecorder
import app.arty.ui.CalendarScreen
import app.arty.ui.HeyArtyScreen
import app.arty.ui.LaterScreen
import app.arty.ui.LiveQuestion
import app.arty.ui.LiveSign
import app.arty.ui.InPageWindowsHost
import app.arty.ui.UnderTheSign
import app.arty.ui.menuBelowSign
import app.arty.ui.topTakenBySign
import app.arty.ui.quietUnderAWindow
import app.arty.ui.LecturesScreen
import app.arty.ui.ChatScreen
import app.arty.ui.ArtyBoxScreen
import app.arty.ui.CheckInsScreen
import app.arty.ui.ComputersScreen
import app.arty.ui.MemoryScreen
import app.arty.ui.NotificationsScreen
import app.arty.ui.OwnPcScreen
import app.arty.ui.UndoScreen
import app.arty.ui.UpdateBanner
import app.arty.ui.SchedulesScreen
import app.arty.ui.ScreenSwitchScreen
import app.arty.ui.SettingsScreen
import app.arty.ui.TasksScreen
import app.arty.ui.UpdatesScreen
import androidx.compose.ui.graphics.Color as ComposeColor
import androidx.compose.ui.unit.dp
import app.arty.ui.ArtyMotion
import app.arty.ui.artyBackground
import app.arty.ui.pressScale
import app.arty.ui.rememberArrivals
import app.arty.ui.riseIn
import app.arty.ui.softShadow

internal enum class Tab(val label: String, val icon: ImageVector, val inBar: Boolean = true) {
    Chat("Chat", ArtyIcons.Chat),
    Updates("Updates", ArtyIcons.Bell),
    Tasks("Tasks", ArtyIcons.Tasks),
    Calendar("Calendar", ArtyIcons.Calendar),
    More("More", ArtyIcons.More),
    Schedules("Schedules", ArtyIcons.Clock, inBar = false),
    CheckIns("Check-ins", ArtyIcons.Call, inBar = false),
    Lectures("Lectures", ArtyIcons.Book, inBar = false),
    Memory("Memory", ArtyIcons.Brain, inBar = false),
    Later("Answer later", ArtyIcons.Clock, inBar = false),
    Undo("Undo", ArtyIcons.Undo, inBar = false),
    Computers("Computers", ArtyIcons.Computer, inBar = false),
    OwnPc("Arty's PC", ArtyIcons.Computer, inBar = false),
    Settings("Arty's settings", ArtyIcons.Sliders, inBar = false),
    ArtyBox("ArtyBox", ArtyIcons.Person, inBar = false),
    Notifications("Notifications", ArtyIcons.Bell, inBar = false),
    WorkApps("Work other apps", ArtyIcons.Computer, inBar = false),
    HeyArty(HeyArtyWords.TITLE, ArtyIcons.Mic, inBar = false),
}

class MainActivity : ComponentActivity() {
    private val vm: ArtyViewModel by viewModels()
    private var isPlacingMenu = false

    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }
    private val askMicForCall = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) vm.startCall() else vm.notice = "Calls need microphone access. You can allow it in Settings > Apps > Arty."
    }

    private var checkInToAnswer: Intent? = null
    private val askMicForCheckIn = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        checkInToAnswer?.let { startCheckIn(it, byCall = granted) }
        checkInToAnswer = null
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(SystemBarStyle.dark(Color.TRANSPARENT), SystemBarStyle.dark(Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        if (!Connection.isSet(this)) { // the shareable build, before it knows where Arty is
            startActivity(Intent(this, SetupActivity::class.java))
            finish()
            return
        }
        lifecycle.addObserver(LiveFront(vm.live) { isChangingConfigurations })
        Announcements.ensureChannels(this)
        Announcements.scheduleBackgroundChecks(this)
        LiveConnection.start(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
        if (savedInstanceState == null) handleLaunch(intent)
        setContent { ArtyTheme { CompositionLocalProvider(LocalArtyMedia provides vm.media) { UnderTheSign(vm) { ArtyApp(vm) } } } }
    }

    override fun onStart() {
        super.onStart()
        vm.setOnScreen(true)
        HeyArty.isArtyOnScreen = true
    }

    override fun onResume() {
        super.onResume()
        HeyArty.startWhileOpen(this)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        vm.live.focusChanged(hasFocus, isChangingConfigurations)
    }

    override fun onWindowStartingActionMode(callback: ActionMode.Callback, type: Int): ActionMode? {
        if (isPlacingMenu || vm.liveState.sign == null || type != ActionMode.TYPE_FLOATING) return super.onWindowStartingActionMode(callback, type)
        val page = window.decorView
        isPlacingMenu = true
        return try {
            menuBelowSign(page, currentFocus ?: page, callback, signBottom = { vm.signRoom.signBottom }, onNoRoom = vm.live::leave)
        } finally {
            isPlacingMenu = false
        }
    }

    override fun onStop() {
        HeyArty.isArtyOnScreen = false
        vm.setOnScreen(false)
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLaunch(intent)
    }

    /** What opened the app: a share from another app, a widget button, or a notification. */
    private fun handleLaunch(intent: Intent?) {
        takeSharedText(intent)
        if (!LaunchToken.isOurs(this, intent)) return
        when (intent?.getStringExtra(ArtyWidget.EXTRA_ACTION)) {
            ArtyWidget.TALK -> vm.requestVoice()
            ArtyWidget.CALL ->
                if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) vm.startCall()
                else askMicForCall.launch(Manifest.permission.RECORD_AUDIO)
        }
        if (intent?.getBooleanExtra(Announcements.EXTRA_OPEN_UPDATES, false) == true) vm.showUpdates()
        intent?.getStringExtra(Announcements.EXTRA_OPEN_CHAT)?.let { vm.openById(it) }
        if (intent?.getBooleanExtra(CheckInCalls.EXTRA_OPEN_PAGE, false) == true) vm.showCheckIns()
        if (intent?.hasExtra(CheckInCalls.EXTRA_START) == true) answerCheckIn(intent)
    }

    private fun answerCheckIn(intent: Intent) {
        val byCall = intent.getBooleanExtra(CheckInCalls.EXTRA_BY_CALL, false)
        val canTalk = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        CheckInCalls.clear(this, intent.getLongExtra(CheckInCalls.EXTRA_START, 0))
        if (!byCall || canTalk) return startCheckIn(intent, byCall)
        checkInToAnswer = intent
        askMicForCheckIn.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun startCheckIn(intent: Intent, byCall: Boolean) =
        vm.startCheckIn(intent.getLongExtra(CheckInCalls.EXTRA_START, 0), intent.getDoubleExtra(CheckInCalls.EXTRA_DUE, 0.0), byCall)

    /** "Share to Arty" from another app: text goes in the message box, files become attachments. */
    private fun takeSharedText(intent: Intent?) {
        if (intent?.action != Intent.ACTION_SEND && intent?.action != Intent.ACTION_SEND_MULTIPLE) return
        intent.getStringExtra(Intent.EXTRA_TEXT)?.let { vm.draft = it }
        val files = if (intent.action == Intent.ACTION_SEND_MULTIPLE) {
            IntentCompat.getParcelableArrayListExtra(intent, Intent.EXTRA_STREAM, Uri::class.java).orEmpty()
        } else {
            listOfNotNull(IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java))
        }
        if (files.isNotEmpty()) vm.attach(files)
        vm.showChat()
    }
}

@Composable
private fun ArtyApp(vm: ArtyViewModel) {
    // Calls and texts Arty sets up, from any tab (or a voice call with Arty).
    val screenCards = remember(vm) { ScreenCards(vm::screenReadingOf, vm::workScreen, vm::askToLookAgain) }
    PhoneActionHandler(vm.phoneRequests, onNotice = { vm.notice = it }, screenCards = screenCards)
    if (vm.inCall) {
        CallScreen(vm)
        InPageWindowsHost()
        return
    }
    LiveQuestion(vm)
    Column(Modifier.fillMaxSize().artyBackground()) {
        LiveSign(vm)
        Box(Modifier.weight(1f).consumeWindowInsets(topTakenBySign(vm.isSignRoomTaken, WindowInsets.safeDrawing))) {
            ArtyTabs(vm)
            InPageWindowsHost()
        }
    }
}

@Composable
private fun ArtyTabs(vm: ArtyViewModel) {
    var tab by rememberSaveable { mutableStateOf(Tab.Chat) }
    LaunchedEffect(vm.chatRequests) { if (vm.chatRequests > 0) tab = Tab.Chat }
    LaunchedEffect(vm.tasksRequests) { if (vm.tasksRequests > 0) tab = Tab.Tasks }
    LaunchedEffect(vm.checkInsRequests) { if (vm.checkInsRequests > 0) tab = Tab.CheckIns }
    LaunchedEffect(vm.updatesRequests) { if (vm.updatesRequests > 0) tab = Tab.Updates }
    BackHandler(enabled = !tab.inBar) { tab = Tab.More }
    val snackbar = remember { SnackbarHostState() }
    val context = LocalContext.current
    val askMicForLecture = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) LectureRecorder.start(context)
        else vm.notice = "Recording lectures needs microphone access. You can allow it in Settings > Apps > Arty."
    }
    LaunchedEffect(vm.notice) {
        vm.notice?.let { text ->
            val file = vm.noticeFile
            vm.noticeFile = null
            val result = snackbar.showSnackbar(text, actionLabel = if (file != null) "Open" else null, withDismissAction = file != null)
            if (result == SnackbarResult.ActionPerformed && file != null) {
                val open = Intent(Intent.ACTION_VIEW).setDataAndType(file, context.contentResolver.getType(file)).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                try {
                    context.startActivity(open)
                } catch (error: ActivityNotFoundException) {
                    vm.notice = "No app on this phone opens that kind of file. It's in Downloads."
                }
            }
            if (vm.notice == text) vm.notice = null
        }
    }
    Scaffold(
        modifier = Modifier.quietUnderAWindow().artyBackground(),
        containerColor = ComposeColor.Transparent,
        contentColor = ArtyColors.Text,
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            Column {
                HorizontalDivider(color = ArtyColors.Line)
                NavigationBar(containerColor = ArtyColors.Ink.copy(alpha = NAV_BAR_ALPHA), tonalElevation = 0.dp) {
                    Tab.entries.filter { it.inBar }.forEach { item ->
                        val waiting = (item == Tab.Tasks && vm.tasks.any { it.status == "waiting" }) ||
                            (item == Tab.Updates && tab != Tab.Updates && vm.unseenUpdates > 0)
                        val selected = tab == item || (item == Tab.More && !tab.inBar)
                        NavigationBarItem(
                            selected = selected,
                            onClick = { tab = item },
                            icon = {
                                BadgedBox(badge = { if (waiting) Badge(containerColor = ArtyColors.Signal) }) {
                                    Icon(item.icon, contentDescription = item.label)
                                }
                            },
                            label = {
                                Text(
                                    item.label, maxLines = 1, softWrap = false, style = MaterialTheme.typography.labelSmall,
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                                )
                            },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = ArtyColors.SignalText, selectedTextColor = ArtyColors.Text,
                                unselectedIconColor = ArtyColors.TextDim, unselectedTextColor = ArtyColors.TextDim,
                                indicatorColor = ArtyColors.LineStrong,
                            ),
                        )
                    }
                }
            }
        },
    ) { padding ->
        // Consuming the bar padding stops the chat's imePadding from adding the bar height again above the keyboard.
        Column(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)) {
            vm.appUpdate?.let { UpdateBanner(it, vm.updateSource.releasePage, onDismiss = vm::dismissAppUpdate) }
            Crossfade(tab, Modifier.weight(1f).fillMaxWidth(), ArtyMotion.quick(), label = "tab") { shown ->
                when (shown) {
                    Tab.Chat -> ChatScreen(vm)
                    Tab.Updates -> UpdatesScreen(vm)
                    Tab.Tasks -> TasksScreen(vm)
                    Tab.Calendar -> CalendarScreen(vm)
                    Tab.More -> MoreScreen(Tab.entries.filterNot { it.inBar }, onOpen = { tab = it })
                    Tab.Lectures -> LecturesScreen(
                        vm,
                        onRecord = {
                            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                                LectureRecorder.start(context)
                            } else {
                                askMicForLecture.launch(Manifest.permission.RECORD_AUDIO)
                            }
                        },
                        onStop = { LectureRecorder.stop(context) },
                    )
                    Tab.Schedules -> SchedulesScreen(vm)
                    Tab.CheckIns -> CheckInsScreen(vm)
                    Tab.Memory -> MemoryScreen(vm)
                    Tab.Later -> LaterScreen(vm)
                    Tab.Undo -> UndoScreen(vm)
                    Tab.Computers -> ComputersScreen()
                    Tab.OwnPc -> OwnPcScreen(onNotice = { vm.notice = it })
                    Tab.Settings -> SettingsScreen(onNotice = { vm.notice = it })
                    Tab.ArtyBox -> ArtyBoxScreen()
                    Tab.Notifications -> NotificationsScreen()
                    Tab.WorkApps -> ScreenSwitchScreen()
                    Tab.HeyArty -> HeyArtyScreen()
                }
            }
        }
    }
}

private const val NAV_BAR_ALPHA = 0.92f

@Composable
private fun MoreScreen(pages: List<Tab>, onOpen: (Tab) -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("More", style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(start = 4.dp, bottom = 4.dp))
        val arrivals = rememberArrivals()
        pages.forEach { page ->
            val press = remember { MutableInteractionSource() }
            val shape = MaterialTheme.shapes.medium
            Row(
                Modifier.fillMaxWidth().riseIn(arrivals, page).pressScale(press).softShadow(shape).clip(shape)
                    .background(ArtyColors.Surface).border(1.dp, ArtyColors.Line, shape)
                    .clickable(interactionSource = press, indication = LocalIndication.current) { onOpen(page) }
                    .padding(horizontal = 14.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(page.icon, contentDescription = null, tint = ArtyColors.TextDim, modifier = Modifier.size(22.dp))
                Text(page.label, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f).padding(start = 16.dp))
                Icon(ArtyIcons.Chevron, contentDescription = null, tint = ArtyColors.TextFaint, modifier = Modifier.size(18.dp))
            }
        }
    }
}
