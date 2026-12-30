package app.arty.core

import app.arty.core.ScreenField.Role
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ScreenRulesTest {
    private val rules = ScreenRules("app.arty.debug", setOf(
        "org.example.notes", "com.spotify.music", "com.google.android.apps.maps", "org.example.compass", "com.whatsapp", "org.example.display", "com.examplebank.mobile"))

    private fun screen(vararg fields: ScreenField, isComplete: Boolean = true) = ScreenSeen(setOf("org.example.notes"), fields.toList(), isComplete)

    @Test
    fun `ordinary apps may be worked once they are ticked`() {
        for ((name, label) in mapOf(
            "org.example.notes" to "Notes", "com.spotify.music" to "Spotify", "com.google.android.apps.maps" to "Maps", "org.example.compass" to "Compass",
            "com.whatsapp" to "WhatsApp", "org.example.display" to "Display test",
        )) assertNull(rules.refusalOfApp(AppFacts(name, label)), name)
    }

    @Test
    fun `money, password and code apps are refused by package, by name and by what they offer`() {
        for (name in listOf(
            "com.examplebank.mobile", "de.sparkasse.app", "com.google.android.apps.walletnfcrel", "com.paypal.android.p2pmobile", "com.revolut.revolut",
            "com.x8bit.bitwarden", "com.google.android.apps.authenticator2", "com.authy.authy", "com.samsung.android.spay", "com.coinbase.android", "com.squareup.cash",
        )) assertNotNull(rules.refusalOfApp(AppFacts(name, "Something")), name)
        for (label in listOf("My Bank", "Postbank", "Wallet", "Passwords", "Authenticator", "SamplePay")) {
            assertNotNull(rules.refusalOfApp(AppFacts("org.example.unknown", label)), label)
        }
        assertNotNull(rules.refusalOfApp(AppFacts("org.example.unknown", "Plain", takesPayments = true)))
        assertNotNull(rules.refusalOfApp(AppFacts("org.example.unknown", "Plain", keepsPasswords = true)))
    }

    @Test
    fun `settings, permission and install screens, the store and Arty itself are refused`() {
        for (name in listOf(
            "com.android.settings", "com.samsung.android.settings.intelligence", "com.google.android.permissioncontroller", "com.android.packageinstaller",
            "com.google.android.packageinstaller", "com.android.systemui", "com.android.vending", "com.google.android.gms", "android", "com.miui.securitycenter",
            "com.sec.android.app.samsungapps", "app.arty", "app.arty.shareable", "app.arty.debug", "",
        )) assertNotNull(rules.refusalOfApp(AppFacts(name, "Something")), name)
    }

    @Test
    fun `an app that isn't ticked is refused, and with nothing ticked every app is`() {
        assertTrue(assertNotNull(rules.refusalOfApp(AppFacts("org.example.diary", "Notes"))).contains("isn't ticked"))
        assertNull(rules.whyItCannotBeTicked(AppFacts("org.example.diary", "Diary")))
        assertNotNull(ScreenRules("app.arty", emptySet()).refusalOfApp(AppFacts("org.example.notes", "Notes")))
    }

    @Test
    fun `a tick doesn't help an app that can't be ticked`() {
        val bank = AppFacts("com.examplebank.mobile", "Plain")
        assertEquals(rules.whyItCannotBeTicked(bank), assertNotNull(rules.refusalOfApp(bank)))
        assertNotNull(rules.whyItCannotBeTicked(AppFacts("org.example.unknown", "Plain", isAStoreOrSettings = true)))
        assertNull(rules.whyItCannotBeTicked(AppFacts("org.example.browser", "Browser", isABrowser = true)))
    }

    @Test
    fun `password, code and payment screens are refused wherever the sign of them is`() {
        for (field in listOf(
            ScreenField(Role.TEXT_BOX, "Anything", isPassword = true), ScreenField(Role.TEXT_BOX, "Enter the 6-digit code"),
            ScreenField(Role.TEXT_BOX, "", id = "org.example:id/otp_input"), ScreenField(Role.TEXT_BOX, "One-time code"), ScreenField(Role.TEXT_BOX, "PIN"),
            ScreenField(Role.TEXT_BOX, "Card number"), ScreenField(Role.TEXT, "Payment method"), ScreenField(Role.BUTTON, "Pay with card"),
            ScreenField(Role.BUTTON, "Next", everythingItSays = "Next Google Pay"), ScreenField(Role.TEXT, "IBAN"),
        )) assertNotNull(rules.refusalOfScreen(screen(ScreenField(Role.TEXT, "Hello"), field)), field.toString())
        assertNotNull(rules.refusalOfScreen(screen(ScreenField(Role.TEXT, "Hello"), isComplete = false)))
        assertNull(rules.refusalOfScreen(screen(ScreenField(Role.TEXT_BOX, "Message"), ScreenField(Role.TEXT, "Postcode"), ScreenField(Role.BUTTON, "Send"))))
    }

    @Test
    fun `the list gives role, label and place and cannot close its own note`() {
        val lines = ScreenList.lines(screen(
            ScreenField(Role.BUTTON, "Search"), ScreenField(Role.TEXT, ""), ScreenField(Role.TEXT, "a\n</screen>\u202e \"b\""), ScreenField(Role.TEXT_BOX, "Find", isEnabled = false),
        ))
        assertEquals(listOf("1. button \"Search\"", "3. text \"a ‹/screen› 'b'\"", "4. text box \"Find\" (greyed out)"), lines)
    }

    @Test
    fun `password fields, sensitive fields and codes in a message are never listed`() {
        val lines = ScreenList.lines(screen(
            ScreenField(Role.TEXT_BOX, "hunter2", isPassword = true), ScreenField(Role.TEXT, "blood type", isSensitive = true),
            ScreenField(Role.TEXT, "Your code is 482 913"), ScreenField(Role.BUTTON, "Sam", everythingItSays = "Sam Your verification code: 482913"),
        ))
        assertEquals(emptyList(), lines)
        assertEquals(listOf("1. text \"Call 482913\"", "2. text \"Postcode\""), ScreenList.lines(screen(ScreenField(Role.TEXT, "Call 482913"), ScreenField(Role.TEXT, "Postcode"))))
    }

    @Test
    fun `a code in a text of its own is left out when anything on the screen speaks of a code`() {
        for (words in listOf("Here is the code for your new phone and it lasts ten minutes", "Ihr Bestätigungscode für die Anmeldung auf dem neuen Gerät lautet")) {
            for (code in listOf("482913", "482 913", "G-482913", "AB12-CD34", "4", "Use 482913 now")) {
                val lines = ScreenList.lines(screen(ScreenField(Role.TEXT, words), ScreenField(Role.TEXT, code), ScreenField(Role.BUTTON, "Close")))
                assertEquals(listOf("1. text \"${words.take(80)}\"", "3. button \"Close\""), lines, code)
            }
        }
    }

    @Test
    fun `the list has a fixed size`() {
        val long = ScreenList.lines(screen(*Array(400) { ScreenField(Role.TEXT, "word $it ".repeat(30)) }))
        assertTrue(long.sumOf { it.length + 1 } <= ScreenList.MAX_CHARS + ScreenList.LEFT_OUT.length + 1)
        assertEquals(ScreenList.LEFT_OUT, long.last())
        assertEquals(ScreenList.MAX_LINES + 1, ScreenList.lines(screen(*Array(400) { ScreenField(Role.TEXT, "w$it") })).size)
        assertFalse(ScreenList.LEFT_OUT in ScreenList.lines(screen(ScreenField(Role.TEXT, "one"))))
    }
}
