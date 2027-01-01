package app.arty.phone

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import app.arty.core.AppFacts
import java.io.File
import java.lang.reflect.Proxy
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class ScreenSwitchTest {
    private var ticked = setOf("org.example.notes", "org.example.vault", "org.example.tunnel", "org.example.gone")

    private val editor: SharedPreferences.Editor = standIn { itself, method, given ->
        if (method == "putStringSet") ticked = (given[1] as Set<*>).map { it.toString() }.toSet()
        itself.takeIf { method == "putStringSet" }
    }

    private val prefs: SharedPreferences = standIn { _, method, _ -> if (method == "getStringSet") ticked else editor }

    private val phone = object : ContextWrapper(null) {
        override fun getSharedPreferences(name: String, mode: Int): SharedPreferences = prefs
        override fun getPackageName(): String = "app.arty"
    }

    private inline fun <reified T : Any> standIn(crossinline answer: (Any, String, Array<out Any?>) -> Any?): T =
        Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { itself, method, given -> answer(itself, method.name, given.orEmpty()) } as T

    @Test
    fun `an app ticked before that is now blocked loses its tick, and the others keep theirs`() {
        ScreenSwitch.untickTheBlocked(phone as Context, listOf(
            AppFacts("org.example.notes", "Notes"), AppFacts("org.example.vault", "Vault"), AppFacts("org.example.tunnel", "Tunnel", offersAVpn = true), AppFacts("org.example.bank", "Bank"),
        ))
        assertEquals(setOf("org.example.notes", "org.example.gone"), ticked)
    }

    private class Answers(private val yesTo: Set<String> = emptySet()) : AppAnswers {
        override fun offers(service: String) = service in yesTo
        override fun opens(action: String) = action in yesTo
        override fun opensLink(link: String) = link in yesTo
        override fun opensAnyWebsite() = WEBSITES in yesTo
        override fun ownsTheDevice() = OWNER in yesTo
    }

    @Test
    fun `each answer of Android becomes the fact it stands for`() {
        val nothing = AppFacts("org.example.any", "Any")
        fun factsWith(vararg yesTo: String) = ScreenSwitch.factsFrom(InstalledApp("Any", "org.example.any"), Answers(yesTo.toSet()))
        assertEquals(nothing, factsWith())
        assertEquals(nothing.copy(offersAVpn = true), factsWith("android.net.VpnService"))
        for (link in listOf("ssh://x", "rdp://x", "vnc://x")) assertEquals(nothing.copy(opensOtherComputers = true), factsWith(link), link)
        for (link in listOf("mdoc:x", "openid4vp://x", "eid://x")) assertEquals(nothing.copy(provesIdentity = true), factsWith(link), link)
        for (answer in listOf(OWNER, "android.app.action.GET_PROVISIONING_MODE")) assertEquals(nothing.copy(managesTheDevice = true), factsWith(answer), answer)
        for (link in listOf("upi://pay", "bitcoin:x", "ethereum:x")) assertEquals(nothing.copy(takesPayments = true), factsWith(link), link)
        assertEquals(nothing.copy(takesPayments = true), factsWith("android.nfc.cardemulation.action.HOST_APDU_SERVICE"))
        for (answer in listOf("android.service.autofill.AutofillService", "android.service.credentials.CredentialProviderService", "otpauth://totp/x")) {
            assertEquals(nothing.copy(keepsPasswords = true), factsWith(answer), answer)
        }
        for (answer in listOf("market://details?id=app.arty", "android.settings.SETTINGS")) assertEquals(nothing.copy(isAStoreOrSettings = true), factsWith(answer), answer)
        assertEquals(nothing.copy(isABrowser = true), factsWith(WEBSITES))
    }

    @Test
    fun `the start holds to the rules with the facts it was given`() {
        val notes = AppFacts("org.example.notes", "Notes")
        assertEquals(null, ScreenSwitch.whyNot(phone, notes, isReady = true))
        assertEquals(null, ScreenSwitch.whyNot(phone, null, isReady = true))
        for (refused in listOf(notes.copy(offersAVpn = true), notes.copy(takesPayments = true), AppFacts("org.example.other", "Other"))) {
            assertTrue(ScreenSwitch.whyNot(phone, refused, isReady = true) != null, refused.toString())
        }
        assertTrue("is off" in ScreenSwitch.whyNot(phone, notes, isReady = false).orEmpty())
        val begin = source("phone/ScreenService.kt").substringAfter("private fun begin(").substringBefore("startActivity(")
        assertTrue("ScreenSwitch.whyNot(this, app)?.let { return it }" in begin && "ScreenRun(plan, app, ScreenSwitch.rules(this)," in begin)
    }

    @Test
    fun `the card and the start are wired to the lookups with a limit`() {
        val actions = source("phone/PhoneActions.kt")
        val lookups = actions.substringAfter("private fun AllowCardDialog(").lines().filter { "findContacts(" in it }
        assertEquals(1, lookups.size)
        assertTrue(lookups.all { "CONTACTS_LIMIT_MS) { findContacts(" in it }, lookups.toString())
        for (wire in listOf(
            "LaunchedEffect(card) { card.findApps() }", "LaunchedEffect(card, card.app) { card.check() }", "LaunchedEffect(card, card.starting) {", "onDispose(card::close)",
            "PhoneAction.SCREEN -> card.mayBeAllowed && hasSeenTheEnd", "PhoneAction.SCREEN -> return card.allow()", "card.note?.let { Text(it", "onDismissRequest = ::close",
            "ScreenSwitch.whyNot(context, app?.let { ScreenSwitch.factsOf(context, it) })", "screenCards.allow(action.screen ?: return@LaunchedEffect, app, card::isOpen)",
        )) assertTrue(wire in actions, wire)
        val work = source("ArtyViewModel.kt").substringAfter("fun workScreen(").substringBefore("\n    }\n")
        assertTrue("startWork({ ScreenSwitch.factsOf(getApplication(), app) }, isStillOpen) { facts ->" in work && "ScreenService.start(plan, facts, " in work)
    }

    @Test
    fun `a card that was put away is closed before it is gone, and one that started goes by itself`() {
        val card = source("phone/PhoneActions.kt").substringAfter("fun AllowCardDialog(").substringBefore("\n}\n")
        assertTrue("fun close() {\n        card.close()\n        onDone()\n    }" in card)
        assertTrue("card::isOpen)\n        if (card.isOpen) onDone()" in card)
        assertTrue("dismissButton = { ArtyTextButton(\"Cancel\", onClick = ::close," in card)
        assertTrue("startWork({ ScreenSwitch.factsOf(getApplication(), app) }, isStillOpen) { facts ->\n" in source("ArtyViewModel.kt"))
        assertTrue("\n            ScreenService.start(plan, facts, card.shownBefore, ::tellWhatTheScreenShowed)\n        }?.let { notice = it }" in source("ArtyViewModel.kt"))
    }

    private fun source(name: String) = File("src/main/kotlin/app/arty/$name").readText()

    @Test
    fun `the ticks are looked through when Android starts the service and when the page is opened`() {
        assertTrue("ScreenSwitch.untickTheBlocked(" in source("phone/ScreenService.kt").substringAfter("fun onServiceConnected()").substringBefore("\n    }\n"))
        assertTrue("untickTheBlocked(" in source("phone/ScreenSwitch.kt").substringAfter("fun choices(").substringBefore("\n    }\n"))
    }

    @Test
    fun `the page says which kinds of apps are left out`() {
        val said = source("ui/ScreenSettings.kt").lines().single { "can't be ticked" in it }
        for (kind in listOf("money", "insurance", "government", "identity", "passwords", "vaults", "terminals", "remote control", "VPN", "device management")) assertTrue(kind in said, kind)
    }

    private companion object {
        const val WEBSITES = "any website"
        const val OWNER = "owns the device"
    }
}
