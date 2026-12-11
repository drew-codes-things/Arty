package app.arty

import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

class ManifestPermissionsTest {
    private val manifest = File("src/main/AndroidManifest.xml").readText()

    private fun declares(permission: String) = manifest.contains("<uses-permission android:name=\"android.permission.$permission\" />")

    @Test
    fun `the webview can record because both audio permissions are declared`() {
        assertTrue(declares("RECORD_AUDIO"))
        assertTrue(declares("MODIFY_AUDIO_SETTINGS"))
    }
}
