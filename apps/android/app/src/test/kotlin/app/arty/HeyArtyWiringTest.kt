package app.arty

import android.app.NotificationManager
import app.arty.wake.NameNotices
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class HeyArtyWiringTest {
    private val sources = File("src/main/kotlin").walkTopDown().filter { it.extension == "kt" }.associate { it.name to it.readText() }
    private val manifest = File("src/main/AndroidManifest.xml").readText()
    private val build = File("build.gradle.kts").readText()

    private fun filesWith(words: String) = sources.filterValues { words in it }.keys

    private fun bodyOf(file: String, function: String) = sources.getValue(file).substringAfter("fun $function(").substringBefore("\n    }\n")

    @Test
    fun `it is off until it is switched on`() {
        assertTrue("getBoolean(PREF_ON, false)" in sources.getValue("HeyArty.kt"))
    }

    @Test
    fun `the listening is a microphone service no other app can start`() {
        val service = manifest.substringAfter("android:name=\".wake.NameService\"").substringBefore("/>")
        assertTrue("android:exported=\"false\"" in service && "android:foregroundServiceType=\"microphone\"" in service)
    }

    @Test
    fun `the library is touched in one file, and only after the switch was seen on`() {
        assertEquals(setOf("OnnxModels.kt"), filesWith("ai.onnxruntime"))
        assertEquals(setOf("OnnxModels.kt", "NameService.kt", "HeyArtyViewModel.kt", "HeyArty.kt"), filesWith("OnnxModels"))
        assertTrue("if (!isOn(context)) return" in bodyOf("HeyArty.kt", "startWhileOpen").lines().take(2).joinToString())
    }

    @Test
    fun `the library's own sender of usage data is taken out, so the library isn't loaded and nothing is sent when the app starts`() {
        val sender = manifest.substringAfter("<provider\n            android:name=\"ai.onnxruntime.TelemetryInitializer\"").substringBefore("/>")
        assertTrue("tools:node=\"remove\"" in sender)
        assertTrue("OrtEnvironment.getEnvironment().apply { setTelemetry(false) }" in sources.getValue("OnnxModels.kt"))
        val merged = File("build/intermediates/merged_manifests").walkTopDown().filter { it.name == "AndroidManifest.xml" }.map { it.readText() }.toList()
        assertTrue(merged.none { "ai.onnxruntime" in it })
    }

    @Test
    fun `what the library's native part looks up by name keeps its name`() {
        assertTrue("-keep class ai.onnxruntime.** { *; }" in File("proguard-rules.pro").readText())
    }

    @Test
    fun `listening starts only from the open app, and a restart of the phone tells that it doesn't listen`() {
        assertEquals(setOf("HeyArty.kt", "MainActivity.kt"), filesWith("startWhileOpen("))
        assertTrue("HeyArty.startWhileOpen(this)" in bodyOf("MainActivity.kt", "onResume"))
        assertTrue("HeyArty.tellAfterRestart(context)" in bodyOf("LiveConnection.kt", "onReceive"))
        assertTrue("if (intent == null || !showListening()) return giveUp(HeyArtyWords.NOT_LISTENING)" in sources.getValue("NameService.kt"))
        assertFalse("startForegroundService" in sources.getValue("HeyArty.kt"))
    }

    @Test
    fun `the microphone permission is asked for at the switch, and the notification has a stop button`() {
        assertEquals(1, Regex("askMicrophone.launch").findAll(sources.getValue("HeyArtyScreen.kt")).count())
        assertTrue("if (on && !HeyArty.mayListen(context)) askMicrophone.launch(Manifest.permission.RECORD_AUDIO) else screen.switch(on)" in sources.getValue("HeyArtyScreen.kt"))
        assertTrue(".addAction(0, HeyArtyWords.STOP, PendingIntent.getService(" in bodyOf("NameNotices.kt", "listening").ifEmpty { sources.getValue("NameNotices.kt") })
        assertTrue("HeyArty.setOn(this, false)" in bodyOf("NameService.kt", "onStartCommand"))
    }

    @Test
    fun `the name starts the voice request the widget starts`() {
        assertTrue(".putExtra(ArtyWidget.EXTRA_ACTION, ArtyWidget.TALK)" in sources.getValue("NameNotices.kt"))
        assertTrue("ArtyWidget.TALK -> vm.requestVoice()" in sources.getValue("MainActivity.kt"))
    }

    @Test
    fun `no sound is written or logged`() {
        val listening = listOf("NameService.kt", "PhoneMicrophone.kt", "OnnxModels.kt", "HeyArtyViewModel.kt").map(sources::getValue) +
            listOf("NameListener.kt", "NameWatch.kt", "SentenceRecorder.kt", "WakeSpotter.kt", "SpeechGate.kt").map { File("../core/src/main/kotlin/app/arty/core/$it").readText() }
        for (way in listOf("OutputStream", "writeBytes", "writeText", "MediaRecorder(", "openFileOutput", "contentToString", "\$heard", "\$samples", "\$sound")) {
            assertTrue(listening.none { way in it }, way)
        }
    }

    @Test
    fun `the model files are in the repository once, and the notices name both licences`() {
        val kept = File("..").walkTopDown().onEnter { it.name !in setOf("build", ".gradle") }.filter { it.extension in setOf("onnx", "npz") }.toList()
        assertEquals(emptyList(), kept)
        assertTrue("../../../voice/models/hey-arty/" in build)
        val notices = File("../NOTICE").readText()
        for (words in listOf("ONNX Runtime", "MIT License", "Copyright (c) Microsoft Corporation", "speech_embedding", "Apache License 2.0")) assertTrue(words in notices, words)
    }

    @Test
    fun `the release holds the library only for the processors of phones`() {
        assertTrue("include(usualProcessor, olderProcessor)" in build && "output.enabled.set(isRelease == (processor != null))" in build)
        assertTrue("val usualProcessor = \"arm64-v8a\"" in build && "val olderProcessor = \"armeabi-v7a\"" in build)
        assertTrue("jniLibs.useLegacyPackaging = true" in build)
    }

    @Test
    fun `the usual phone's app keeps the file name everything looks for`() {
        assertTrue("if (processor != olderProcessor) output.outputFileName.set(\"app-\${variant.flavorName}-\${variant.buildType}.apk\")" in build)
    }

    @Test
    fun `no build type brings the library's sender of usage data back`() {
        val others = File("src").listFiles()!!.filter { it.name !in setOf("main", "test") }.map { it.resolve("AndroidManifest.xml") }.filter { it.isFile }
        assertTrue(others.none { "onnxruntime" in it.readText() })
        assertFalse("setTelemetry(true)" in sources.values.joinToString())
    }

    @Test
    fun `the notices of the library's parts are packed and can be read on the page`() {
        val name = "onnxruntime-1.32.0-ThirdPartyNotices.txt"
        val notices = File("../licences/$name").readText()
        for (part in listOf("THIRD PARTY SOFTWARE NOTICES", "Boost", "protobuf", "Eigen")) assertTrue(part in notices, part)
        assertTrue("onnxruntime-android:1.32.0" in build && "file(\"../licences/$name\")" in build)
        val page = sources.getValue("HeyArtyScreen.kt")
        assertTrue("\"licences/$name\"" in page && "PartsNotices(remember { readParts() })" in page)
    }

    @Test
    fun `the four plain points stand above the switch`() {
        val page = bodyOf("HeyArtyScreen.kt", "HeyArtyPage").ifEmpty { sources.getValue("HeyArtyScreen.kt") }
        assertTrue(page.indexOf("BEFORE_YOU_SWITCH_IT_ON") in 0 until page.indexOf("SwitchLine(HeyArtyWords.SWITCH"))
    }

    @Test
    fun `the voice model is fetched only by a tap, and deleted only while the check is off`() {
        assertEquals(setOf("HeyArtyViewModel.kt"), filesWith(".speakerModel("))
        assertTrue("ArtyButton(onClick = actions.fetchModel" in sources.getValue("HeyArtyScreen.kt"))
        assertEquals(setOf("HeyArtyViewModel.kt"), filesWith("fetchModel()"))
        assertTrue("if (ownVoice.isWorking || voice.isOn) return" in bodyOf("HeyArtyViewModel.kt", "deleteModel"))
    }

    @Test
    fun `it doesn't listen without its notice, a swiped notice comes back, and the page leads to the setting`() {
        val service = bodyOf("NameService.kt", "onStartCommand")
        assertTrue("if (!NameNotices.canShowListening(this)) return giveUp(HeyArtyWords.NEEDS_NOTICE)" in service)
        assertTrue("if (intent?.action == ACTION_SWIPED) NameNotices.showStatus(this, HeyArty.status)" in service.substringAfter("if (listening.isRunning) {").substringBefore("}"))
        assertTrue("if (intent?.action == ACTION_SWIPED || !HeyArty.isOn(this)) return giveUp(null)" in service)
        assertTrue(service.indexOf("canShowListening") in 0 until service.indexOf("showListening()"))
        assertTrue("::watchWith, { NameNotices.canShowListening(this) }, { giveUp(it) }, OnnxModels.voice::forget" in sources.getValue("NameService.kt"))
        assertTrue(".setDeleteIntent(PendingIntent.getService(context, SWIPED_REQUEST, NameService.swipedIntent(context)" in sources.getValue("NameNotices.kt"))
        assertTrue("if (!NameNotices.canShowListening(context)) {\n            status = HeyArtyWords.NEEDS_NOTICE\n            return" in bodyOf("HeyArty.kt", "startWhileOpen"))
        val page = sources.getValue("HeyArtyScreen.kt")
        assertTrue("areNoticesOff = !NameNotices.canShowListening(context)" in page)
        val warning = page.substringAfter("if (areNoticesOff) {").substringBefore("}\n        }")
        assertTrue("AlertLine(HeyArtyWords.NOTICES_OFF)" in warning && "ArtyButton(onClick = actions.openNoticeSettings)" in warning)
        assertTrue("openNoticeSettings = { NotificationSwitches.openAppNotificationSettings(context) }" in page)
    }

    @Test
    fun `the warning and its button come also when the listening stops for it while the page is open`() {
        val page = sources.getValue("HeyArtyScreen.kt").substringAfter("fun HeyArtyScreen() {").substringBefore("\n}\n")
        val look = page.substringAfter("fun look() {").substringBefore("}")
        assertTrue("screen.refresh()" in look && "areNoticesOff = !NameNotices.canShowListening(context)" in look)
        assertTrue("LaunchedEffect(HeyArty.status) { look() }" in page)
        assertTrue(page.substringAfter("LifecycleResumeEffect(Unit) {").trim().startsWith("look()\n"))
    }

    @Test
    fun `the notice counts as shown only when neither Arty's notices nor its own kind are off`() {
        assertTrue(NameNotices.canShow(areAllOff = false, NotificationManager.IMPORTANCE_LOW))
        assertFalse(NameNotices.canShow(areAllOff = true, NotificationManager.IMPORTANCE_LOW))
        assertFalse(NameNotices.canShow(areAllOff = false, NotificationManager.IMPORTANCE_NONE))
        assertFalse(NameNotices.canShow(areAllOff = false, importance = null))
    }

    @Test
    fun `the service checks the voice, obeys a refusal, pauses in a call and stops with its flag`() {
        val service = sources.getValue("NameService.kt")
        assertTrue("NameListener(spotter) { HeyArty.ownVoice(this).isOn }" in service)
        assertTrue("isInCall = audio.mode != AudioManager.MODE_NORMAL," in service)
        assertTrue("listening.stop()" in bodyOf("NameService.kt", "onDestroy"))
        val answer = bodyOf("NameService.kt", "answer")
        assertTrue("val instead = heard.voice?.let(::whyNotFollowed)" in answer)
        assertTrue(answer.substringAfter("when {").trim().startsWith("instead != null -> tellNotFollowed(instead)\n"))
    }

    @Test
    fun `a model that was opened can be closed again`() {
        val models = sources.getValue("OnnxModels.kt")
        assertEquals(2, Regex("override fun close\\(\\) = model.close\\(\\)").findAll(models).count())
        assertTrue("override fun close() = session.close()" in models && "session.closedUnless { it.inputNames.first() }" in models)
    }
}
