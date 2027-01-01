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

    private fun mayBeTicked(name: String, label: String) = rules.whyItCannotBeTicked(AppFacts(name, label)) == null

    @Test
    fun `government, credit, insurance, investing, vault, terminal, remote control, VPN and device management apps can't be ticked`() {
        val byLabel = listOf(
            "HMRC", "GOV.UK One Login", "TurboTax", "Tax Return", "Mein ELSTER Steuer", "AusweisApp", "Digital ID", "ID.me", "ClearScore", "Experian", "Credit Score", "Aviva", "Car Insurance",
            "Versicherung", "PensionBee", "My Pension", "Trading 212", "Trade Republic", "Invest", "Stocks and Shares", "Ledger Live", "Vault", "Photo Vault", "AppLock", "Private Photos",
            "Hidden Gallery", "Terminal", "Termux", "SSH Client", "AnyDesk", "TeamViewer", "Remote Desktop", "NordVPN", "WireGuard", "Intune Company Portal", "Secure Folder",
        )
        assertEquals(emptyList(), byLabel.filter { mayBeTicked("org.example.unknown", it) })
        val byPackage = listOf(
            "uk.gov.hmrc.ptcalc", "gov.irs", "es.gob.example", "fr.gouv.example", "com.clearscore.mobile", "com.experian.example", "com.aviva.example", "com.example.insurance", "com.example.pension",
            "com.example.invest", "com.example.trading", "com.ledger.live", "com.example.galleryvault", "com.example.applock", "com.termux", "com.example.terminal", "org.connectbot",
            "com.teamviewer.teamviewer.market.mobile", "com.anydesk.anydeskandroid", "com.microsoft.rdc.androidx", "com.google.chromeremotedesktop", "com.example.vpn", "com.wireguard.android",
            "com.microsoft.windowsintune.companyportal", "com.samsung.knox.securefolder", "com.example.taxreturn", "moe.shizuku.privileged.api",
        )
        assertEquals(emptyList(), byPackage.filter { mayBeTicked(it, "Something") })
    }

    @Test
    fun `health and identity services, insurers, brokers and banks without the word bank can't be ticked`() {
        assertEquals(emptyList(), listOf("NHS App", "Yoti", "H&R Block", "GEICO Mobile", "State Farm", "Schwab Mobile", "eID", "Seguro", "Freja eID", "My eID", "eID Austria", "FrejaeID", "EID Reader", "eid", "Seguro Social", "Lugar Seguro").filter { mayBeTicked("org.example.unknown", it) })
        val packages = listOf(
            "com.nhs.online.nhsonline", "com.yoti.mobile.android.live", "com.hrblock.blockmobile", "com.geico.mobile", "com.statefarm.pocketagent", "com.schwab.mobile", "com.infonow.bofa",
            "com.wf.wellsfargomobile", "com.citi.citimobile", "com.konylabs.capitalone", "com.pnc.ecommerce.mobile", "com.usaa.mobile.android.usaa", "com.truist.mobile", "com.bunq.android",
        )
        assertEquals(emptyList(), packages.filter { mayBeTicked(it, "Something") })
    }

    @Test
    fun `a vault that looks like a calculator can't be ticked, and a calculator can`() {
        val vaults = listOf("com.hld.anzenbokusucal", "com.flatfish.cal.privacy", "com.hideitpro", "com.kii.safe", "com.netqin.ps", "com.example.calculator.hide", "org.example.calculatorlock", "org.example.secret.calculator")
        assertEquals(emptyList(), vaults.filter { mayBeTicked(it, "Calculator") })
        assertEquals(emptyList(), listOf("Calculator - Hide Photos", "Calculator Lock", "Secret Calculator").filter { mayBeTicked("org.example.unknown", it) })
        val calculators = listOf("com.miui.calculator", "com.google.android.calculator", "com.sec.android.app.popupcalculator", "com.example.photo.calculator", "com.example.calculator.block", "com.example.clock.calculator", "com.example.blockcalculator")
        assertEquals(emptyList(), calculators.filterNot { mayBeTicked(it, "Calculator") })
    }

    @Test
    fun `each word that hides something blocks a calculator, before and after the word and in the package`() {
        val words = listOf("hide", "hidden", "lock", "secret", "private", "privacy", "safe")
        val names = words.flatMap { listOf("Calculator $it", "$it Calculator") } + listOf("hide", "hidden", "lock", "secret").map { "Calculator for photos $it" }
        assertEquals(emptyList(), names.filter { mayBeTicked("org.example.unknown", it) })
        val packages = words.flatMap { listOf("com.example.calculator$it", "com.example.calculator.$it", "com.example.calculator_$it", "com.example.${it}calculator", "com.example.$it.calculator", "com.example.${it}_calculator") }
        assertEquals(emptyList(), packages.filter { mayBeTicked(it, "Something") })
    }

    @Test
    fun `an identity card is blocked however its three letters are written, except as the feast`() {
        val written = listOf("eID", "EID", "eid", "eId", "eiD", "EId", "EiD")
        assertEquals(emptyList(), written.filter { mayBeTicked("org.example.unknown", "$it Reader") })
        assertTrue(mayBeTicked("org.example.unknown", "Eid Reader"))
    }

    @Test
    fun `a bank or broker is known by its whole name at the end of a package too`() {
        assertEquals(emptyList(), listOf("com.truist", "truist.mobile", "com.schwab", "schwab.mobile").filter { mayBeTicked(it, "Something") })
    }

    @Test
    fun `what Android reports of an app blocks it whatever its name is, but a browser with a VPN in it stays a browser`() {
        val plain = AppFacts("org.example.unknown", "Plain")
        for (app in listOf(plain.copy(offersAVpn = true), plain.copy(opensOtherComputers = true), plain.copy(managesTheDevice = true), plain.copy(provesIdentity = true))) {
            assertTrue(assertNotNull(rules.whyItCannotBeTicked(app)).contains("never work those"), app.toString())
        }
        assertNull(rules.whyItCannotBeTicked(plain.copy(offersAVpn = true, isABrowser = true)))
        assertNotNull(rules.whyItCannotBeTicked(plain.copy(managesTheDevice = true, isABrowser = true)))
    }

    @Test
    fun `sixty everyday apps can be ticked`() {
        val everyday = checkNotNull(javaClass.getResource("/everyday-apps.txt")).readText().lines().filter { it.isNotBlank() }.map { it.split(" ", limit = 2) }
        assertEquals(60, everyday.map { it.first() }.distinct().size)
        assertEquals(emptyList(), everyday.filterNot { (name, label) -> mayBeTicked(name, label) })
    }

    @Test
    fun `names that only look like a blocked kind can be ticked`() {
        val lookalikes = listOf(
            "Taxi", "Steuerung", "Shell", "Syntax", "Investigation Games", "TV Remote", "Governor", "Identify Plants", "Airport", "Progressive Overload", "Space Admiral", "Consoles", "Trading Cards",
            "Chip Tuning", "Stockholm", "Woodstock", "Hidden Pictures", "Hidden Pictures Puzzle", "Eid Mubarak Cards", "Happy Eid", "CHIP", "Clockwork Calculator", "Calculator - no ads, privacy", "Altruist",
        )
        assertEquals(emptyList(), lookalikes.filterNot { mayBeTicked("org.example.unknown", it) })
        assertEquals(emptyList(), listOf("taxi.android.client", "com.example.syntax", "com.example.investigation", "com.example.steuerung", "com.example.suspension", "com.altruist.app", "com.truistic.app", "com.schwabing.guide", "com.oberschwab.guide").filterNot { mayBeTicked(it, "Something") })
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
