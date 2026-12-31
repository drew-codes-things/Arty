package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ManifestPermissionsTest {
    private val manifest = File("src/main/AndroidManifest.xml").readText()

    private fun declares(permission: String) = manifest.contains("<uses-permission android:name=\"android.permission.$permission\" />")

    @Test
    fun `the webview can record because both audio permissions are declared`() {
        assertTrue(declares("RECORD_AUDIO"))
        assertTrue(declares("MODIFY_AUDIO_SETTINGS"))
    }

    @Test
    fun `working other apps is switched off as installed and only Android can bind to it`() {
        val service = manifest.substringAfter("android:name=\".phone.ScreenService\"").substringBefore("</service>")
        assertTrue(service.contains("android:enabled=\"false\""))
        assertTrue(service.contains("android:permission=\"android.permission.BIND_ACCESSIBILITY_SERVICE\""))
    }

    @Test
    fun `other apps can't reach a receiver, except the widget and the start of the phone`() {
        val receivers = Regex("<receiver android:name=\"([^\"]+)\" android:exported=\"(\\w+)\"").findAll(manifest).associate { it.groupValues[1] to it.groupValues[2] }
        assertEquals(Regex("<receiver\\b").findAll(manifest).count(), receivers.size)
        assertEquals(setOf(".widget.ArtyWidget", ".notify.StartAfterBoot"), receivers.filterValues { it != "false" }.keys)
        assertEquals("false", receivers[".notify.CheckInReceiver"])
        assertEquals("false", receivers[".notify.DecisionReceiver"])
    }

    @Test
    fun `only the page with the list can tick an app`() {
        val callers = File("src/main/kotlin").walkTopDown().filter { it.extension == "kt" && ".setTicked(" in it.readText() }.map { it.name }.toList()
        assertEquals(listOf("ScreenSettings.kt"), callers)
    }

    @Test
    fun `working other apps hears no events, takes no pictures, draws no gestures and filters no keys`() {
        val declared = Regex("android:(\\w+)=").findAll(File("src/main/res/xml/screen_service.xml").readText()).map { it.groupValues[1] }.toSet()
        assertEquals(setOf("accessibilityFlags", "canRetrieveWindowContent", "description"), declared)
    }

    @Test
    fun `nothing of the app is backed up or moved to another phone`() {
        assertEquals(1, File("src").walkTopDown().count { it.name == "AndroidManifest.xml" })
        for (rule in listOf("allowBackup=\"false\"", "fullBackupContent=\"false\"", "dataExtractionRules=\"@xml/data_extraction_rules\"")) {
            assertTrue("android:$rule" in manifest.substringAfter("<application").substringBefore(">"), rule)
        }
        val rules = File("src/main/res/xml/data_extraction_rules.xml").readText()
        for (way in listOf("cloud-backup", "device-transfer")) {
            val kept = rules.substringAfter("<$way>").substringBefore("</$way>")
            assertEquals(listOf("root", "file", "database", "sharedpref"), Regex("<exclude domain=\"(\\w+)\" />").findAll(kept).map { it.groupValues[1] }.toList(), way)
        }
        assertTrue("<include" !in rules)
    }

    @Test
    fun `the live camera may use the camera, and a phone without one can still install the app`() {
        assertTrue(declares("CAMERA"))
        for (part in listOf("camera", "camera.autofocus")) {
            assertTrue(manifest.contains("<uses-feature android:name=\"android.hardware.$part\" android:required=\"false\" />"), part)
        }
    }
}
