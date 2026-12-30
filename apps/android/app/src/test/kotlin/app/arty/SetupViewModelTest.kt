package app.arty

import app.arty.core.ArtyConfig
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class SetupViewModelTest {
    private val saved = ArtyConfig("http://arty.local:8081", "saved-key", "saved-id", "saved-secret")

    @Test
    fun `the fields begin with the saved connection, and turning the phone keeps what was typed since`() {
        val form = SetupViewModel()
        form.fillOnce(saved, "a notice")
        assertEquals(listOf("http://arty.local:8081", "saved-key", "saved-id", "saved-secret"), listOf(form.address, form.apiKey, form.clientId, form.clientSecret))
        assertTrue(form.behindAccess && form.typingIn)
        assertEquals("a notice", form.problem)
        form.apiKey = "half-ty"
        form.clientSecret = "half-se"
        form.fillOnce(saved, null)
        assertEquals(listOf("half-ty", "half-se", "a notice"), listOf(form.apiKey, form.clientSecret, form.problem))
    }

    @Test
    fun `without a saved connection it starts empty and offers the scan first`() {
        val form = SetupViewModel()
        form.fillOnce(null, null)
        assertEquals(listOf("", "", "", ""), listOf(form.address, form.apiKey, form.clientId, form.clientSecret))
        assertFalse(form.behindAccess || form.typingIn)
    }

    @Test
    fun `the page keeps its fields in the view model`() {
        val page = File("src/main/kotlin/app/arty/SetupActivity.kt").readText()
        listOf("address", "apiKey", "clientId", "clientSecret").forEach { assertTrue("var $it by form::$it\n" in page, it) }
        assertTrue("private val form: SetupViewModel by viewModels()" in page)
    }
}
