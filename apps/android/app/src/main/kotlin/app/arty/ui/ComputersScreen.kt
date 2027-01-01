package app.arty.ui

import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.UriHandler
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import app.arty.core.Activity
import app.arty.core.ArtyClient
import app.arty.core.ArtyException
import app.arty.core.ArtyReply
import app.arty.core.CardPager
import app.arty.core.CompactedMark
import app.arty.core.PermissionAnswers
import app.arty.core.PermissionRequest
import app.arty.core.Phase
import app.arty.core.PlainOutput
import app.arty.core.RemotePoll
import app.arty.core.RemoteSession
import app.arty.core.RemoteSteps
import app.arty.core.RemoteTranscript
import app.arty.core.RemoteView
import app.arty.core.RemoteWords
import app.arty.core.TextLook
import app.arty.core.ToolGroup
import app.arty.core.TranscriptItem
import app.arty.core.TranscriptNote
import app.arty.core.UserMessage
import app.arty.newArtyClient
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val LIST_REFRESH_MS = 5_000L
private const val RETRY_MS = 3_000L
private const val WAIT_SECONDS = 20
private const val MAX_OPEN_REQUESTS = 20
private const val FORBIDDEN = 403
private const val ASK_KEY = "ask-card-"
private const val QUESTION_AWAY = "Arty asks you something: show it"
private const val QUESTION_AWAY_AFTER_MS = 300L
private const val DRAFT_LINES = 3
private val ROOM_FOR_ALL = 320.dp
private val ROOM_FOR_THE_QUESTION = 60.dp
private const val HALF = 2
private val ENDED_STATUSES = setOf(404, 410)
private const val NOT_ALLOWED = "This key can't control Arty CLI. Turn on Arty CLI for this phone on starfire's Arty devices page."
private const val MISSED_NOTE = "Some older lines were dropped."
private const val ENDED_REASON = "This session has ended on the computer, so it can't take messages."

@Composable
fun ComputersScreen() {
    val context = LocalContext.current
    val client = remember { newArtyClient(context.applicationContext) }
    val boxes: MessageBoxes = viewModel()
    var open by remember { mutableStateOf<RemoteSession?>(null) }
    val chosen = open
    if (chosen == null) SessionList(client, onOpen = { open = it }) else SessionView(client, chosen, boxes, onBack = { open = null })
}

@Composable
private fun SessionList(client: ArtyClient, onOpen: (RemoteSession) -> Unit) {
    var sessions by remember { mutableStateOf<List<RemoteSession>?>(null) }
    var problem by remember { mutableStateOf("") }
    LaunchedEffect(Unit) {
        while (true) {
            try {
                sessions = withContext(Dispatchers.IO) { client.remoteSessions() }
                problem = ""
            } catch (error: ArtyException) {
                problem = if (error.status == FORBIDDEN) NOT_ALLOWED else error.message.orEmpty()
                if (error.status == FORBIDDEN) return@LaunchedEffect
            }
            delay(LIST_REFRESH_MS)
        }
    }
    Column(Modifier.fillMaxSize()) {
        Text("Computers", style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(start = 16.dp, top = 12.dp, bottom = 4.dp))
        Text("Computers sharing Arty CLI. Run /remote in Arty CLI to share one.", style = MaterialTheme.typography.bodyMedium,
            color = ArtyColors.TextDim, modifier = Modifier.padding(horizontal = 16.dp))
        if (problem.isNotBlank()) Text(problem, color = ArtyColors.Caution, modifier = Modifier.padding(16.dp))
        val shown = sessions
        val arrivals = rememberArrivals()
        when {
            shown == null && problem.isBlank() -> EmptyState("Looking for computers...")
            shown != null && shown.isEmpty() -> EmptyState("No computer is sharing Arty CLI right now.")
            shown != null -> LazyColumn(contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                items(shown, key = { it.id }) { session ->
                    Card(if (session.waitingFor.isEmpty()) ArtyColors.LineStrong else ArtyColors.Signal, Modifier.arrival(this, arrivals, session.id)) {
                        Text(RemoteView.sessionLine(session), style = MaterialTheme.typography.titleSmall)
                        HiddenNoteLine(RemoteView.sessionNote(session))
                        if (session.waitingFor.isNotEmpty()) Text("Waiting for an answer", style = MaterialTheme.typography.bodySmall, color = ArtyColors.SignalText)
                        Spacer(Modifier.size(8.dp))
                        ArtyButton(onClick = { onOpen(session) }) { Text("Open") }
                    }
                }
            }
        }
    }
}

@Composable
private fun SessionView(client: ArtyClient, session: RemoteSession, boxes: MessageBoxes, onBack: () -> Unit) {
    BackHandler(onBack = onBack)
    val scope = rememberCoroutineScope()
    var transcript by remember(session.id) { mutableStateOf(RemoteTranscript()) }
    var open by remember(session.id) { mutableStateOf(session.waitingFor) }
    var details by remember(session.id) { mutableStateOf(session) }
    var connection by remember(session.id) { mutableStateOf("Connecting...") }
    var connected by remember(session.id) { mutableStateOf(false) }
    var ended by remember(session.id) { mutableStateOf(false) }
    var notice by remember(session.id) { mutableStateOf("") }
    val box = boxes.of(session.id)
    val draft = box.draft
    var answers by remember(session.id) { mutableStateOf(PermissionAnswers()) }
    var pager by remember(session.id) { mutableStateOf(CardPager()) }
    var typing by remember(session.id) { mutableStateOf(false) }
    var readUpTo by remember(session.id) { mutableLongStateOf(0L) }
    var lastEventAt by remember(session.id) { mutableLongStateOf(System.currentTimeMillis()) }
    var quiet by remember(session.id) { mutableStateOf(false) }
    var follow by remember(session.id) { mutableIntStateOf(0) }
    var restedAfter by remember(session.id) { mutableIntStateOf(0) }
    var showJump by remember(session.id) { mutableStateOf(false) }
    val listState = rememberLazyListState()
    val arrivals = rememberArrivals()
    val unfolded = rememberUnfolded(session.id)
    val following = rememberFollowing(session.id, listState, unfolded)
    val cover = remember { FloatingCover() }
    val atBottom by remember { derivedStateOf { !listState.canScrollForward } }
    val isAskingInSight by remember {
        derivedStateOf {
            val view = listState.layoutInfo
            val card = view.visibleItemsInfo.lastOrNull { "${it.key}".startsWith(ASK_KEY) }
            isInSight(card?.let { Stretch(it.offset, it.size) }, view.viewportStartOffset, view.viewportEndOffset)
        }
    }
    val listHeight by remember { derivedStateOf { listState.layoutInfo.viewportSize.height } }
    LaunchedEffect(atBottom) { if (atBottom) showJump = false }
    LaunchedEffect(listHeight) { if (following.isOn && !showJump) follow += 1 }
    LaunchedEffect(lastEventAt) {
        quiet = false
        delay(RemoteWords.FINISHED_AFTER_MS)
        quiet = true
    }
    LaunchedEffect(follow) {
        val jump = follow
        if (jump == 0) return@LaunchedEffect
        val items = snapshotFlow { listState.layoutInfo.totalItemsCount }.first { it > 0 }
        try {
            listState.goToTheEnd(items)
        } finally {
            restedAfter = jump
        }
    }
    LaunchedEffect(session.id) {
        var poll: RemotePoll = RemoteView.firstPoll
        while (!ended) {
            val read = try {
                withContext(Dispatchers.IO) { client.remoteEvents(session.id, poll.after, poll.waitSeconds) }
            } catch (error: ArtyException) {
                if (error.status in ENDED_STATUSES) {
                    ended = true
                    connection = "Session ended"
                    return@LaunchedEffect
                }
                connected = false
                connection = "Reconnecting: ${error.message.orEmpty()}"
                delay(RETRY_MS)
                continue
            }
            val wasAtBottom = !listState.canScrollForward
            read.session?.let { details = it }
            var next = transcript
            if (read.missed && poll.after > 0) next = next.withNote(MISSED_NOTE)
            val seenAt = if (poll == RemoteView.firstPoll || read.missed) null else SystemClock.elapsedRealtime()
            read.events.forEach { next = next.added(it, seenAt) }
            transcript = next
            if (seenAt != null) box.seen(read.events)
            if (read.events.isNotEmpty()) lastEventAt = System.currentTimeMillis()
            val seed = if (poll == RemoteView.firstPoll || read.missed) read.session?.waitingFor.orEmpty() else open
            val asked = open.map { it.requestId }.toSet()
            open = RemoteView.openRequests(seed, read.events).takeLast(MAX_OPEN_REQUESTS)
            answers = answers.askedAgain(read.events).keepOnly(open)
            poll = RemoteView.nextPoll(poll, read.next, WAIT_SECONDS)
            readUpTo = poll.after
            ended = read.ended
            connected = !ended
            connection = if (ended) "Session ended" else "Live"
            if (read.events.isNotEmpty() || read.missed) {
                val hasNewQuestion = open.any { it.requestId !in asked }
                if (following.goesAlong(wasAtBottom, hasNewQuestion)) follow += 1 else showJump = true
            }
        }
    }
    fun act(done: String, action: () -> Unit) {
        scope.launch {
            notice = try {
                withContext(Dispatchers.IO) { action() }
                done
            } catch (error: ArtyException) {
                error.message.orEmpty()
            }
        }
    }
    fun answer(request: PermissionRequest, allow: Boolean) {
        val requestId = request.requestId
        if (!answers.canAnswer(requestId)) return
        answers = answers.begin(requestId)
        scope.launch {
            answers = try {
                withContext(Dispatchers.IO) { client.remoteAnswer(session.id, requestId, allow) }
                notice = if (allow) "Allowed" else "Said no"
                answers.succeeded(requestId, readUpTo)
            } catch (error: ArtyException) {
                answers.failed(requestId, error.message.orEmpty())
            }
        }
    }
    val tooLong = RemoteView.tooLongNote(draft).takeUnless { ended }
    fun send() {
        val text = draft.trim()
        if (text.isEmpty() || ended || tooLong != null) return
        notice = ""
        boxes.send(box) { client.remoteMessage(session.id, it) }
    }
    val asking = if (ended) emptyList() else answers.shown(open)
    val askingIds = asking.map { it.requestId }
    val paging = pager.sync(askingIds)
    LaunchedEffect(askingIds) { pager = pager.sync(askingIds) }
    val activity = RemoteWords.activityOf(transcript, ended, asking.size, if (quiet) RemoteWords.FINISHED_AFTER_MS else 0L)
    val focus = LocalFocusManager.current
    val density = LocalDensity.current
    var room by remember { mutableIntStateOf(Int.MAX_VALUE) }
    val isCramped = asking.isNotEmpty() && room < with(density) { (ROOM_FOR_ALL * fontScale).toPx() }
    val browser = LocalUriHandler.current
    val webOnly = remember(browser) {
        object : UriHandler {
            override fun openUri(uri: String) {
                if (RemoteView.isWebLink(uri)) browser.openUri(uri)
            }
        }
    }
    Column(Modifier.fillMaxSize().imePadding().onSizeChanged { room = it.height }.onPreviewKeyEvent { event ->
        val delta = pagerStep(event.key)
        val isPaging = delta != null && event.type == KeyEventType.KeyDown && paging.isPaged && !typing
        if (isPaging) pager = paging.step(delta!!)
        isPaging
    }) {
        SessionHeader(details, connection, connected, isCramped, onBack)
        val goToTheEnd = {
            following.resume()
            follow += 1
        }
        val goToTheQuestion = {
            focus.clearFocus()
            goToTheEnd()
        }
        Box(Modifier.weight(1f)) {
            CompositionLocalProvider(LocalUriHandler provides webOnly, LocalArtyMedia provides null) {
                LazyColumn(Modifier.fillMaxSize(), state = listState, contentPadding = PaddingValues(12.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(transcript.items, key = { it.id }) { item ->
                        Box(Modifier.riseIn(arrivals, item.id)) {
                            val isWorking = item is ToolGroup && RemoteSteps.isWorking(item, transcript, activity)
                            TranscriptItemView(item, doing = activity.text.takeIf { isWorking }, unfolded)
                        }
                    }
                    if (paging.isPaged) item(key = "ask-pager") {
                        CardPagerBar(paging, onPrevious = { pager = paging.step(-1) }, onNext = { pager = paging.step(1) })
                    }
                    items(asking.filter { paging.isCurrent(it.requestId) }, key = { "$ASK_KEY${it.requestId}" }) { request ->
                        PermissionCard(request, Modifier.riseIn(arrivals, "$ASK_KEY${request.requestId}"), cover, isAtRest = { follow > 0 && restedAfter == follow },
                            sending = answers.isSending(request.requestId), problem = answers.problem(request.requestId),
                            onAllow = { answer(request, allow = true) },
                            onDeny = { answer(request, allow = false) })
                    }
                }
            }
            val isQuestionAway = asking.isNotEmpty() && !isAskingInSight
            val atTheFoot = Modifier.align(Alignment.BottomCenter).padding(bottom = 12.dp).covering(cover)
            if (!isQuestionAway) JumpToLatest(showJump && !atBottom, atTheFoot, goToTheEnd)
            QuestionAway(isQuestionAway, atTheFoot, goToTheQuestion)
        }
        HorizontalDivider(color = ArtyColors.Line)
        val shortened = if (isCramped) Modifier.leavingRoomAbove(ROOM_FOR_THE_QUESTION * density.fontScale).verticalScroll(rememberScrollState()) else Modifier
        Column(Modifier.background(ArtyColors.Surface).then(shortened).padding(horizontal = 12.dp, vertical = 10.dp)) {
            ActivityLine(activity, onShowQuestion = goToTheQuestion.takeIf { asking.isNotEmpty() })
            if (notice.isNotBlank()) Text(notice, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution, modifier = Modifier.padding(top = 4.dp))
            if (box.problem.isNotBlank()) Text(box.problem, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution,
                modifier = Modifier.padding(top = 4.dp).semantics { liveRegion = LiveRegionMode.Polite })
            if (tooLong != null) Text(tooLong, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution,
                modifier = Modifier.padding(top = 4.dp).semantics { liveRegion = LiveRegionMode.Polite })
            if (ended) Text(ENDED_REASON, style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim, modifier = Modifier.padding(top = 4.dp))
            Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = draft, onValueChange = box::edit, enabled = !ended, readOnly = box.isSending,
                    placeholder = { Text(if (ended) "Session ended" else "Message Arty CLI", maxLines = 1, overflow = TextOverflow.Ellipsis) }, maxLines = DRAFT_LINES,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { send() }),
                    shape = RoundedCornerShape(ArtyRadius.ExtraLarge),
                    colors = artyFieldColors(),
                    modifier = Modifier.weight(1f).onFocusChanged { typing = it.isFocused },
                )
                ArtyButton(onClick = ::send, enabled = !ended && tooLong == null && !box.isSending) { Text(if (box.isSending) "Sending..." else "Send") }
                if (activity.phase.isBusy) {
                    ArtyOutlinedButton(onClick = { act("Asked the computer to stop") { client.remoteInterrupt(session.id) } }) { Text("Stop") }
                }
            }
        }
    }
}

private fun Modifier.leavingRoomAbove(room: Dp): Modifier = layout { bar, limits ->
    val most = (limits.maxHeight - room.roundToPx()).coerceAtLeast(limits.maxHeight / HALF)
    val placed = bar.measure(limits.copy(maxHeight = most))
    layout(placed.width, placed.height) { placed.place(0, 0) }
}

@Composable
private fun JumpToLatest(visible: Boolean, modifier: Modifier, onClick: () -> Unit) {
    AnimatedVisibility(
        visible = visible,
        enter = fadeIn(ArtyMotion.quick()) + slideInVertically(ArtyMotion.rise()) { it / 2 },
        exit = fadeOut(ArtyMotion.quick()) + slideOutVertically(ArtyMotion.quick()) { it / 2 },
        modifier = modifier,
    ) {
        ArtyQuietButton(onClick = onClick, modifier = Modifier.floatShadow(CircleShape)) { Text("Jump to latest") }
    }
}

@Composable
internal fun QuestionAway(visible: Boolean, modifier: Modifier, onClick: () -> Unit) {
    var isShown by remember { mutableStateOf(false) }
    LaunchedEffect(visible) {
        if (visible) delay(QUESTION_AWAY_AFTER_MS)
        isShown = visible
    }
    if (visible && isShown) ArtyButton(onClick = onClick, modifier = modifier.heightIn(min = 48.dp).floatShadow(CircleShape)
        .semantics { liveRegion = LiveRegionMode.Assertive }) { Text(QUESTION_AWAY) }
}

@Composable
private fun SessionHeader(session: RemoteSession, connection: String, connected: Boolean, isShort: Boolean, onBack: () -> Unit) {
    if (isShort) Row(verticalAlignment = Alignment.CenterVertically) {
        ArtyTextButton("‹ Computers", onClick = onBack, modifier = Modifier.padding(start = 4.dp))
        Text(RemoteView.sessionTitle(session), style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f).padding(horizontal = 8.dp))
    } else Column(Modifier.fillMaxWidth().padding(bottom = 8.dp)) {
        ArtyTextButton("‹ Computers", onClick = onBack, modifier = Modifier.padding(start = 4.dp))
        Text(RemoteView.sessionTitle(session), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(horizontal = 16.dp))
        Text(RemoteView.sessionDetails(session), style = MaterialTheme.typography.bodySmall, color = ArtyColors.TextDim,
            modifier = Modifier.padding(horizontal = 16.dp))
        Box(Modifier.padding(horizontal = 16.dp)) { HiddenNoteLine(RemoteView.sessionNote(session)) }
        Row(Modifier.padding(horizontal = 16.dp, vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(7.dp).clip(CircleShape).background(if (connected) ArtyColors.Signal else ArtyColors.TextFaint))
            Spacer(Modifier.width(6.dp))
            Text(connection, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
        }
    }
    HorizontalDivider(color = ArtyColors.Line)
}

@Composable
private fun ActivityLine(activity: Activity, onShowQuestion: (() -> Unit)?) {
    val colour = when (activity.phase) {
        Phase.Waiting -> ArtyColors.Caution
        Phase.Finished -> ArtyColors.Text
        else -> ArtyColors.TextDim
    }
    val tapping = if (onShowQuestion == null) Modifier else Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(role = Role.Button, onClick = onShowQuestion)
    Row(tapping, verticalAlignment = Alignment.CenterVertically) {
        if (activity.phase == Phase.Working) MovingSign(Modifier.padding(end = 8.dp))
        Text(activity.text, style = MaterialTheme.typography.bodySmall, color = colour)
    }
}

@Composable
private fun TranscriptItemView(item: TranscriptItem, doing: String?, unfolded: Unfolded) {
    when (item) {
        is TranscriptNote -> Text(item.text, style = MaterialTheme.typography.bodySmall,
            color = if (item.problem) ArtyColors.Caution else ArtyColors.TextDim, modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp))
        is ToolGroup -> ToolGroupView(item, doing, unfolded)
        is CompactedMark -> CompactedMarkView(item, unfolded)
        is UserMessage -> Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.End) {
            Text(item.who, style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
            Text(item.text, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(top = 2.dp)
                .background(ArtyColors.Raised, YourBubbleShape).padding(horizontal = 14.dp, vertical = 8.dp))
        }
        is ArtyReply -> Column(Modifier.fillMaxWidth()) {
            Text("Arty", style = MaterialTheme.typography.labelSmall, color = ArtyColors.TextFaint)
            MarkdownText(item.text, Modifier.padding(top = 4.dp))
        }
    }
}

@Composable
private fun ToolGroupView(group: ToolGroup, doing: String?, unfolded: Unfolded) {
    val owner = "${group.id}"
    val isOpen = owner in unfolded
    Column {
        if (doing != null) WorkingStepsLine(doing, group.since, isOpen) { unfolded.turn(owner) }
        else StepsLine(remember(group) { RemoteWords.toolSummary(group.steps) }, isOpen, { unfolded.turn(owner) })
        if (isOpen) StepsList(remember(group, doing != null) { RemoteSteps.rows(group, doing != null) }, owner, unfolded) { row ->
            val step = group.steps[row.key.toInt()]
            remember(step, doing != null) { RemoteSteps.opened(step, doing != null) }
        }
    }
}

@Composable
private fun CompactedMarkView(mark: CompactedMark, unfolded: Unfolded) {
    val owner = "${mark.id}"
    Column {
        StepsLine(RemoteTranscript.COMPACTED_LINE, owner in unfolded, { unfolded.turn(owner) })
        if (owner in unfolded) {
            HiddenNote(mark.summary)
            Preview(mark.summary.ifBlank { RemoteTranscript.NO_SUMMARY_SHOWN })
        }
    }
}

@Composable
private fun Preview(text: String, scroll: ScrollState = rememberScrollState(), lines: SeenLines? = null) {
    val shown = remember(text) { coloured(PlainOutput.written(text), TextLook.CHANGES) }
    Text(shown, fontFamily = PlexMono, fontSize = 12.sp, lineHeight = 17.sp, color = ArtyColors.TextDim, onTextLayout = { lines?.laidOut(it) },
        modifier = Modifier.padding(vertical = 4.dp).fillMaxWidth().heightIn(max = 240.dp)
            .clip(MaterialTheme.shapes.small).background(ArtyColors.Sunken).border(1.dp, ArtyColors.Line, MaterialTheme.shapes.small)
            .verticalScroll(scroll).padding(10.dp).then(if (lines == null) Modifier else Modifier.watchedBy(lines)))
}

private fun pagerStep(key: Key): Int? = when (key) {
    Key.DirectionLeft -> -1
    Key.DirectionRight -> 1
    else -> null
}

@Composable
private fun CardPagerBar(paging: CardPager, onPrevious: () -> Unit, onNext: () -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
        ArtyOutlinedButton(onClick = onPrevious, enabled = paging.canGoBack,
            modifier = Modifier.heightIn(min = 48.dp).semantics { contentDescription = "Previous question" }) { Text("<") }
        Text(paging.label, style = MaterialTheme.typography.bodyMedium, color = ArtyColors.TextDim,
            modifier = Modifier.padding(horizontal = 16.dp).semantics { liveRegion = LiveRegionMode.Polite })
        ArtyOutlinedButton(onClick = onNext, enabled = paging.canGoForward,
            modifier = Modifier.heightIn(min = 48.dp).semantics { contentDescription = "Next question" }) { Text(">") }
    }
}

@Composable
private fun PermissionCard(request: PermissionRequest, modifier: Modifier, cover: FloatingCover, isAtRest: () -> Boolean, sending: Boolean, problem: String, onAllow: () -> Unit, onDeny: () -> Unit) {
    val prompt = RemoteView.permissionPrompt(request)
    val hold = rememberAnswerHold(request.requestId)
    val answerable = !sending && hold.ready
    val inSight = remember(prompt) { PromptInSight(hasPreview = prompt.preview.isNotBlank(), cover, isAtRest) }
    HeldQuestion(hold, modifier) {
        Card(ArtyColors.Signal) {
            Text(prompt.heading, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold,
                onTextLayout = inSight.heading::laidOut, modifier = Modifier.watchedBy(inSight.heading))
            HiddenNoteLine(RemoteView.permissionNote(request))
            if (prompt.preview.isNotBlank()) Preview(prompt.preview, inSight.box, inSight.preview)
            if (problem.isNotBlank()) Text(problem, style = MaterialTheme.typography.bodySmall, color = ArtyColors.Caution, modifier = Modifier.padding(top = 4.dp))
            MoreToRead(inSight.hasMore)
            Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ArtyButton(onClick = onAllow, enabled = answerable, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) { Text("Allow") }
                ArtyOutlinedButton(onClick = onDeny, enabled = answerable, modifier = Modifier.weight(1f).heightIn(min = 48.dp)) { Text("Deny") }
            }
        }
    }
}
