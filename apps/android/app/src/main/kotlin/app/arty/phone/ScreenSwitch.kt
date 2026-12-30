package app.arty.phone

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import android.service.autofill.AutofillService
import app.arty.core.AppFacts
import app.arty.core.ScreenReadings
import app.arty.core.ScreenRules

data class AppChoice(val app: InstalledApp, val isABrowser: Boolean, val isTicked: Boolean)

object ScreenSwitch {
    private const val PREFS = "screen_work"
    private const val PREF_ON = "on"
    private const val PREF_TICKED = "ticked"
    private const val MOST_APPS_TOLD = 200
    private const val MOST_NAME_CHARS = 200
    private const val STORE_LINK = "market://details?id=app.arty"
    private const val SIGN_IN_CODE_LINK = "otpauth://totp/x"
    private val PAYMENT_LINKS = listOf("upi://pay", "bitcoin:x", "ethereum:x")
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

    fun choices(context: Context): List<AppChoice> {
        val rules = rules(context)
        val ticked = ticked(context)
        return launchableApps(context).distinctBy { it.packageName }.map { it to factsOf(context, it) }.filter { (_, facts) -> rules.whyItCannotBeTicked(facts) == null }
            .map { (app, facts) -> AppChoice(app, facts.isABrowser, app.packageName in ticked) }.sortedBy { it.app.label.lowercase() }
    }

    fun tickedNames(context: Context): List<String> {
        val ticked = ticked(context)
        return launchableApps(context).filter { it.packageName in ticked }.take(MOST_APPS_TOLD)
            .flatMap { listOf(it.label, it.packageName) }.map { it.take(MOST_NAME_CHARS) }.distinct()
    }

    fun factsOf(context: Context, app: InstalledApp): AppFacts {
        val manager = context.packageManager
        fun offers(service: String) = manager.queryIntentServices(Intent(service).setPackage(app.packageName), 0).isNotEmpty()
        fun opens(intent: Intent) = manager.queryIntentActivities(intent.setPackage(app.packageName), PackageManager.MATCH_ALL).isNotEmpty()
        fun opensLink(link: String) = opens(Intent(Intent.ACTION_VIEW, Uri.parse(link)))
        return AppFacts(
            app.packageName, app.label, takesPayments = offers(TAP_CARD_SERVICE) || PAYMENT_LINKS.any(::opensLink),
            keepsPasswords = offers(AutofillService.SERVICE_INTERFACE) || offers(PASSWORD_PROVIDER_SERVICE) || opensLink(SIGN_IN_CODE_LINK),
            isAStoreOrSettings = opensLink(STORE_LINK) || opens(Intent(Settings.ACTION_SETTINGS)),
            isABrowser = opens(Intent(Intent.ACTION_VIEW, Uri.fromParts("http", "", null)).addCategory(Intent.CATEGORY_BROWSABLE)),
        )
    }

    fun whyNot(context: Context, app: InstalledApp?): String? = when {
        !isReady(context) -> "Working other apps is off. You can turn it on under More, Work other apps."
        app == null -> null
        else -> rules(context).refusalOfApp(factsOf(context, app))
    }
}
