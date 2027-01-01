package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class LiveCameraWiringTest {
    private fun source(name: String) = File("src/main/kotlin/app/arty/$name").readText()

    private fun body(text: String, start: String): String {
        assertEquals(2, text.split(start).size, "$start is not there exactly once")
        return text.substringAfter(start).substringBefore("\n    }\n")
    }

    private val activity = source("MainActivity.kt")
    private val model = source("ArtyViewModel.kt")

    @Test
    fun `leaving the front and anything over the sign end it, a turned phone does not`() {
        assertEquals(
            "super.onWindowFocusChanged(hasFocus)\n        vm.live.focusChanged(hasFocus, isChangingConfigurations)",
            body(activity, "override fun onWindowFocusChanged(hasFocus: Boolean) {").trim(),
        )
        assertTrue("\n        lifecycle.addObserver(LiveFront(vm.live) { isChangingConfigurations })\n" in activity)
    }

    @Test
    fun `a call with Arty, another chat and a lost network end it`() {
        assertTrue("live.keepTo(null)" in body(model, "fun startCall() {"))
        assertTrue("live.keepTo(ChatIds.plain(current.id))" in body(model, "fun newChat() {"))
        assertTrue("live.keepTo(ChatIds.plain(current.id))" in body(model, "fun open(conversation: Conversation) {"))
        assertTrue("live.networkLost()" in model.substringAfter("override fun onLost(network: Network) {").substringBefore("}\n            }"))
        assertTrue("live.close()" in body(model, "override fun onCleared() {"))
    }

    @Test
    fun `a model that can't see ends it and greys Live out with a sentence`() {
        for (chosen in listOf("fun chooseModel(model: String) {", "fun refreshModels() = viewModelScope.launch {", "private fun finishTurn(conversationId: String, reply: StoredMessage) {")) {
            assertTrue("live.keepToModel(canWatch)" in body(model, chosen), chosen)
        }
        assertTrue("enabled = vm.canWatch && vm.liveState.sign == null" in composable("LiveButton"))
        assertTrue("if (!vm.isLiveOffered || vm.canWatch) return" in composable("LiveNote"))
        assertTrue("LiveCameraWords.MODEL_CANT_SEE" in composable("LiveNote"))
        assertTrue("semantics { liveRegion = LiveRegionMode.Polite }" in composable("LiveNote"))
        assertTrue("\n    val canWatch: Boolean get() = models.firstOrNull { it.id == current.model }?.canWatch != false\n" in model)
        assertTrue("\n        LiveNote(vm)\n" in source("ui/ChatScreen.kt"))
    }

    @Test
    fun `the sign lies above every tab`() {
        val screen = activity.substringAfter("    Column(Modifier.fillMaxSize().artyBackground()) {\n").substringBefore("\n    }\n")
        assertEquals(listOf("LiveSign", "Box", "ArtyTabs"), Regex("(LiveSign|Box|ArtyTabs)\\(").findAll(screen).map { it.groupValues[1] }.toList())
    }

    @Test
    fun `no picture reaches storage, a log or the list of recent apps`() {
        for (name in listOf("phone/PhoneCamera.kt", "ui/LiveCameraViews.kt")) {
            for (never in listOf("java.io.File", "FileOutputStream", "MediaStore", "Log.", "println", "SharedPreferences", "cacheDir", "filesDir")) {
                assertFalse(never in source(name), "$never in $name")
            }
        }
        assertTrue("HiddenFromScreenshots()" in source("ui/LiveCameraViews.kt"))
    }

    private fun composable(name: String) = source("ui/LiveCameraViews.kt").substringAfter("fun $name(").substringBefore("\n}\n")

    @Test
    fun `only the button that says yes agrees, closing the question any other way is a no`() {
        val question = composable("LiveQuestion")
        assertTrue("\n        onDismissRequest = vm.live::refuse,\n" in question)
        assertTrue("dismissButton = { ArtyTextButton(LiveCameraWords.NO, onClick = vm.live::refuse," in question)
        assertTrue("confirmButton = { ArtyTextButton(LiveCameraWords.YES, onClick = { if (vm.live.agree()) askAndroid.launch(" in question)
        assertEquals(1, source("ui/LiveCameraViews.kt").split("agree()").size - 1)
    }

    @Test
    fun `the answer about the permission is what Android says about the camera`() {
        assertTrue("RequestMultiplePermissions()) {\n        vm.live.permissionAnswered(isCameraAllowed(context))\n    }" in composable("LiveQuestion"))
    }

    @Test
    fun `the sign is there as soon as the camera is, without waiting for a picture`() {
        val views = source("ui/LiveCameraViews.kt")
        val sign = composable("LiveSign")
        assertTrue("\n    if (sign == null) {\n" in sign)
        assertEquals(1, Regex("\\breturn\\b").findAll(sign).count())
        assertEquals(listOf("vm.livePreview?.let { Image(it,"), Regex("vm\\.livePreview\\S* \\{ Image\\(it,|livePreview").findAll(views).map { it.value }.toList())
    }

    @Test
    fun `the page is kept out of the recent apps before anything can end the drawing of the sign`() {
        assertTrue("KeepOutOfRecentApps(isWatching = sign != null)" in composable("LiveSign").substringBefore("if (sign == null)"))
    }

    @Test
    fun `the sign says that Arty is watching and for how long, in one row and in two`() {
        assertEquals(2, composable("LiveSign").split("SignWords(vm, sign, Modifier.weight(1f))").size - 1)
        val words = composable("SignWords")
        assertTrue("        Text(LiveCameraWords.WATCHING, " in words)
        assertTrue("        Text(sign.time, " in words)
    }

    @Test
    fun `the camera and the private pages keep screenshots away through the same count, so neither gives up what the other needs`() {
        val touching = File("src/main/kotlin/app/arty").walk().filter { it.extension == "kt" && "FLAG_SECURE" in it.readText() }.map { it.name }.sorted().toList()
        assertEquals(listOf("Private.kt", "SetupActivity.kt"), touching)
        val views = source("ui/LiveCameraViews.kt")
        assertTrue("isHidden = staysHidden(isWatching, isFocused, isHidden)" in views)
        assertTrue("if (isWatching || isHidden) HiddenFromScreenshots()" in views)
    }

    @Test
    fun `an Allow card scrolls once, with the window it is in, and still knows when its end was seen`() {
        val cards = source("phone/PhoneActions.kt")
        assertFalse("verticalScroll(" in cards)
        assertTrue("scroll = scroll," in cards)
        assertTrue("if (hold.ready && !scroll.canScrollForward) hasSeenTheEnd = true" in cards)
        val dialog = source("ui/InPageWindows.kt").substringAfter("fun ArtyDialog(").substringBefore("\n}\n")
        assertEquals(2, dialog.split("verticalScroll(scroll)").size - 1)
        assertEquals(2, dialog.split("verticalScroll(").size - 1)
    }

    @Test
    fun `a message that goes out by itself closes the microphone first`() {
        assertTrue(body(model, "private fun startTurn(").substringAfter("{\n").trim().startsWith("live.dropWords()"))
    }

    @Test
    fun `a photo asks for the camera first, as Android refuses the camera app to an app that declares it without a yes`() {
        val chat = source("ui/ChatScreen.kt")
        assertTrue("if (isCameraAllowed(context)) openCamera() else askingForPhoto = true" in chat)
    }

    @Test
    fun `everything the app opens itself goes through the windows that stay under the sign`() {
        val ownWindow = Regex("\\b(AlertDialog|BasicAlertDialog|Dialog|ModalBottomSheet|DropdownMenu|ExposedDropdownMenu|Popup)\\(")
        val found = File("src/main/kotlin/app/arty").walk().filter { it.extension == "kt" && ownWindow.containsMatchIn(it.readText()) }.map { it.name }.toList()
        assertEquals(listOf("InPageWindows.kt"), found)
        val windows = source("ui/InPageWindows.kt")
        for (window in listOf("AlertDialog(", "ModalBottomSheet(", "DropdownMenu(", "Dialog(onDismissRequest")) {
            val lines = windows.lines()
            val at = lines.indexOfFirst { window in it && !it.startsWith("import") && !it.startsWith("fun ") }
            assertTrue(lines.subList(maxOf(0, at - 4), at + 1).any { Regex("if \\(!.*staysUnderTheSign\\(\\)").containsMatchIn(it) }, window)
        }
    }

    @Test
    fun `they lie over the tabs and below the sign, on the tabs and in a call`() {
        val page = activity.substringAfter("private fun ArtyApp(").substringBefore("\n}\n")
        val sign = page.indexOf("LiveSign(vm)")
        assertTrue(sign in 0 until page.indexOf("Box(Modifier.weight(1f)"))
        assertTrue("ArtyTabs(vm)" in page.substringAfter("Box(Modifier.weight(1f)").substringBefore("InPageWindowsHost()"))
        assertEquals(3, page.split("InPageWindowsHost()").size)
        assertTrue("topTakenBySign(vm.isSignRoomTaken, WindowInsets.safeDrawing)" in page)
    }

    @Test
    fun `the microphone button opens the phone's window only while no sign is up`() {
        val chat = source("ui/ChatScreen.kt")
        val pressed = chat.substringAfter("fun listenNow() {").substringBefore("\n    }\n").trim()
        assertTrue(pressed.startsWith("if (vm.live.pressMicrophone() != TalkWay.PhoneWindow) return\n        try {\n            listen.launch("))
        assertEquals(2, chat.split("listen.launch(").size)
        assertTrue("onClick = ::listenNow" in chat)
    }

    @Test
    fun `one owner holds the camera, the microphone and the page, and the message box gives up the microphone when it goes`() {
        val wired = model.substringAfter("val live = LiveCamera(").substringBefore("\n    )\n")
        for (part in listOf("eye = lens,", "ear = PhoneEar(application),", "phone = phone,", "page = LiveOnPage(),", "room = signRoom,")) {
            assertTrue(part in wired, part)
        }
        assertTrue("private val phone = PhoneSenses(application)\n    private val lens = LiveLens(PhoneCamera(application), phone::clockMs)" in model)
        assertEquals(listOf("ArtyViewModel.kt", "PhoneEar.kt"), File("src/main/kotlin/app/arty").walk().filter { it.extension == "kt" && "PhoneEar(" in it.readText() }.map { it.name }.sorted().toList())
        assertTrue("DisposableEffect(vm.current.id) { onDispose { vm.live.dropWords() } }" in source("ui/ChatScreen.kt"))
    }

    @Test
    fun `the page passes on what the owner says without a decision of its own`() {
        val page = model.substringAfter("private inner class LiveOnPage : LivePage {").substringBefore("\n    }\n")
        for (step in listOf(
            "show(state: LiveCameraState) { liveState = state }", "showWords(words: String?) { liveWords = words }",
            "openChat(): String? = ChatIds.plain(current.id)", "addLine(text: String) = keepLiveLine(text)",
            "send(heard: String, sending: LiveSending) { this@ArtyViewModel.send(heard, spoken = true, heardIn = sending) }", "hush() = stopTheAnswer()",
        )) assertTrue(step in page, step)
        assertFalse(Regex("\\b(if|when)\\b").containsMatchIn(page))
    }

    @Test
    fun `a message is sent with the session of its own chat`() {
        val turn = body(model, "private fun startTurn(")
        assertTrue("val liveSession = ChatIds.plain(conversationId)?.let(live::sessionFor)" in turn)
        assertTrue("turnId, workApps, liveSession, heardIn, isSpoken)" in turn)
    }

    @Test
    fun `a message heard under the sign never waits to go out by itself, and a press on Retry sends it as any other`() {
        assertTrue("startTurn(heardIn)" in body(model, "fun send(text: String, spoken: Boolean = false, heardIn: LiveSending? = null) {"))
        assertTrue("failStart(conversationId, error, mayGoLater = heardIn == null)" in body(model, "private fun startTurn("))
        assertTrue("(asked?.time ?: System.currentTimeMillis()), mayGoLater)" in body(model, "private fun failStart("))
        assertTrue(body(model, "private fun sendHeld() {").trim().endsWith("startTurn()"))
    }

    @Test
    fun `every button of the sign is drawn and passes its press on`() {
        val views = source("ui/LiveCameraViews.kt")
        assertTrue("sign.buttons.forEach { button ->\n    SignButtonView(button, onPress = { vm.live.press(button) })\n}" in views)
        val drawn = views.substringAfter("private fun SignButtonView(").substringBefore("\n}\n")
        assertEquals(2, drawn.split("onClick = onPress,").size - 1)
        assertTrue("onSizeChanged { vm.signRoom.measured(it.height) }" in views)
        assertTrue("height(with(LocalDensity.current) { vm.signRoom.emptyHeight.toDp() })" in views)
    }

    @Test
    fun `sheets and dialogs under the sign keep clear of the edges of the screen`() {
        val windows = source("ui/InPageWindows.kt")
        assertTrue("Box(Modifier.matchParentSize().windowInsetsPadding(WindowInsets.safeDrawing)" in windows)
        assertTrue("consumeWindowInsets(topTakenBySign(vm.isSignRoomTaken, WindowInsets.safeDrawing))" in activity)
    }

    @Test
    fun `the room of the sign is empty before anything moves up, and every card says that the camera is on`() {
        assertTrue("isSignRoomTaken = isTaken" in model)
        assertTrue("if (vm.isSignRoomTaken) Spacer(" in source("ui/LiveCameraViews.kt"))
        assertTrue("if (LocalIsCameraOn.current) Text(LiveCameraWords.ON_DURING_A_QUESTION" in source("ui/NewQuestion.kt"))
        for (card in listOf("phone/PhoneActions.kt", "ui/ManageScreens.kt", "ui/ComputersScreen.kt")) assertTrue("HeldQuestion(hold" in source(card), card)
    }

    @Test
    fun `an Allow card for a text comes without Android's question for the contacts while the camera is on`() {
        assertTrue("action.kind == PhoneAction.TEXT && !isAllowed && !ways.isCameraOn() -> askOnceForContacts()\n            action.needsAllowCard -> requests.showCard(action)" in source("phone/PhoneDesk.kt"))
        val handler = source("phone/PhoneActions.kt").substringAfter("fun PhoneActionHandler(")
        assertTrue("val isCameraOn by rememberUpdatedState(LocalIsCameraOn.current)\n" in handler && "override fun isCameraOn() = isCameraOn\n" in handler)
    }

    @Test
    fun `Arty's own notifications don't drop over the sign`() {
        assertTrue(".setSilent(isQuiet)" in source("notify/Announcements.kt"))
        assertTrue("Announcements.isQuiet = isTaken" in model)
        assertTrue("live.close()" in body(model, "override fun onCleared() {"))
    }

    @Test
    fun `the menu for selected text hangs below the sign or the camera ends`() {
        assertTrue("menuBelowSign(" in body(activity, "override fun onWindowStartingActionMode(callback: ActionMode.Callback, type: Int): ActionMode? {"))
        assertTrue("if (isPlacingMenu ||" in activity)
        val menu = source("ui/MenuBelowSign.kt")
        assertTrue("FloatingMenu.hangsFrom(" in menu)
        assertTrue("?: return onNoRoom()" in menu)
        assertTrue("signBottom = { vm.signRoom.signBottom }, onNoRoom = vm.live::leave)" in activity)
    }
}
