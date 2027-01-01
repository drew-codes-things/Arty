package app.arty.phone

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.net.VpnService
import android.provider.Settings
import android.service.autofill.AutofillService
import app.arty.core.AppFacts
import app.arty.core.ScreenReadings
import app.arty.core.ScreenRules

data class AppChoice(val app: InstalledApp, val isABrowser: Boolean, val isTicked: Boolean)

interface AppAnswers {
    fun offers(service: String): Boolean
    fun opens(action: String): Boolean
    fun opensLink(link: String): Boolean
    fun opensAnyWebsite(): Boolean
    fun ownsTheDevice(): Boolean
}

private class AskAndroid(context: Context, private val packageName: String) : AppAnswers {
    private val manager = context.packageManager
    private val policies = context.getSystemService(DevicePolicyManager::class.java)

    override fun offers(service: String) = manager.queryIntentServices(Intent(service).setPackage(packageName), 0).isNotEmpty()
    override fun opens(action: String) = opens(Intent(action))
    override fun opensLink(link: String) = opens(Intent(Intent.ACTION_VIEW, Uri.parse(link)))
    override fun opensAnyWebsite() = opens(Intent(Intent.ACTION_VIEW, Uri.fromParts("http", "", null)).addCategory(Intent.CATEGORY_BROWSABLE))
    override fun ownsTheDevice() = policies.isDeviceOwnerApp(packageName) || policies.isProfileOwnerApp(packageName)

    private fun opens(intent: Intent) = manager.queryIntentActivities(intent.setPackage(packageName), PackageManager.MATCH_ALL).isNotEmpty()
}

object ScreenSwitch {
    private const val PREFS = "screen_work"
    private const val PREF_ON = "on"
    private const val PREF_TICKED = "ticked"
    private const val MOST_APPS_TOLD = 200
    private const val MOST_NAME_CHARS = 200
    private const val STORE_LINK = "market://details?id=app.arty"
    private const val SIGN_IN_CODE_LINK = "otpauth://totp/x"
    private val PAYMENT_LINKS = listOf("upi://pay", "bitcoin:x", "ethereum:x")
    private val IDENTITY_LINKS = listOf("mdoc:x", "openid4vp://x", "eid://x")
    private val OTHER_COMPUTER_LINKS = listOf("ssh://x", "rdp://x", "vnc://x")
    private const val DEVICE_OWNER_SETUP = "android.app.action.GET_PROVISIONING_MODE"
    private const val TAP_CARD_SERVICE = "android.nfc.cardemulation.action.HOST_APDU_SERVICE"
    private const val PASSWORD_PROVIDER_SERVICE = "android.service.credentials.CredentialProviderService"

    val readings = ScreenReadings()

    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun isOn(context: Context): Boolean = prefs(context).getBoolean(PREF_ON, false)

    fun setOn(context: Context, on: Boolean) {
        if (!on) readings.forget()
        prefs(context).edit().putBoolean(PREF_ON, on).apply()
        val state = if (on) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DISABLED
        context.packageManager.setComponentEnabledSetting(ComponentName(context, ScreenService::class.java), state, PackageManager.DONT_KILL_APP)
    }

    fun isReady(context: Context): Boolean = isOn(context) && ScreenService.isConnected

    private fun ticked(context: Context): Set<String> = prefs(context).getStringSet(PREF_TICKED, null).orEmpty()

    fun rules(context: Context) = ScreenRules(context.packageName, ticked(context))

    fun setTicked(context: Context, choice: AppChoice, isTicked: Boolean) {
        val others = ticked(context) - choice.app.packageName
        prefs(context).edit().putStringSet(PREF_TICKED, if (isTicked) others + choice.app.packageName else others).apply()
    }

    fun untickTheBlocked(context: Context, apps: List<AppFacts> = tickedApps(context).map { factsOf(context, it) }) {
        val blocked = rules(context).losingTheirTick(apps)
        if (blocked.isNotEmpty()) prefs(context).edit().putStringSet(PREF_TICKED, ticked(context) - blocked).apply()
    }

    private fun tickedApps(context: Context): List<InstalledApp> {
        val ticked = ticked(context)
        return launchableApps(context).filter { it.packageName in ticked }
    }

    fun choices(context: Context): List<AppChoice> {
        val installed = launchableApps(context).distinctBy { it.packageName }.map { it to factsOf(context, it) }
        untickTheBlocked(context, installed.map { (_, facts) -> facts })
        val rules = rules(context)
        val ticked = ticked(context)
        return installed.filter { (_, facts) -> rules.whyItCannotBeTicked(facts) == null }
            .map { (app, facts) -> AppChoice(app, facts.isABrowser, app.packageName in ticked) }.sortedBy { it.app.label.lowercase() }
    }

    fun tickedNames(context: Context): List<String> {
        return tickedApps(context).take(MOST_APPS_TOLD)
            .flatMap { listOf(it.label, it.packageName) }.map { it.take(MOST_NAME_CHARS) }.distinct()
    }

    fun factsOf(context: Context, app: InstalledApp): AppFacts = factsFrom(app, AskAndroid(context, app.packageName))

    fun factsFrom(app: InstalledApp, answers: AppAnswers): AppFacts = AppFacts(
        app.packageName, app.label, takesPayments = answers.offers(TAP_CARD_SERVICE) || PAYMENT_LINKS.any(answers::opensLink),
        keepsPasswords = answers.offers(AutofillService.SERVICE_INTERFACE) || answers.offers(PASSWORD_PROVIDER_SERVICE) || answers.opensLink(SIGN_IN_CODE_LINK),
        isAStoreOrSettings = answers.opensLink(STORE_LINK) || answers.opens(Settings.ACTION_SETTINGS), isABrowser = answers.opensAnyWebsite(),
        offersAVpn = answers.offers(VpnService.SERVICE_INTERFACE), opensOtherComputers = OTHER_COMPUTER_LINKS.any(answers::opensLink),
        managesTheDevice = answers.ownsTheDevice() || answers.opens(DEVICE_OWNER_SETUP), provesIdentity = IDENTITY_LINKS.any(answers::opensLink),
    )

    fun whyNot(context: Context, app: AppFacts?, isReady: Boolean = isReady(context)): String? = when {
        !isReady -> "Working other apps is off. You can turn it on under More, Work other apps."
        app == null -> null
        else -> rules(context).refusalOfApp(app)
    }
}
