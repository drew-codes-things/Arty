package app.arty

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import app.arty.core.ArtyBoxGate
import app.arty.core.ArtyClient
import app.arty.core.ArtyConfig
import app.arty.core.UnreadableNetworks

/**
 * The one way the app, its background work and its widget reach Arty, using [Connection]. Before the shareable
 * build has been set up there's nowhere to connect to, and every request fails with "couldn't reach".
 */
fun newArtyClient(context: Context, config: ArtyConfig = Connection.current(context) ?: ArtyConfig("", "")): ArtyClient =
    ArtyClient(config, networkNow = networksOf(context))

fun newArtyBoxGate(context: Context, config: ArtyConfig): ArtyBoxGate = ArtyBoxGate(
    needsProof = config.baseUrl.trim().startsWith(PLAIN_HTTP, ignoreCase = true),
    prove = { newArtyClient(context, config).confirmBrainBeforeSharingKey() },
    networkNow = networksOf(context),
)

fun isOnWifi(context: Context): Boolean = try {
    val connectivity = context.getSystemService(ConnectivityManager::class.java)
    connectivity.getNetworkCapabilities(connectivity.activeNetwork)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
} catch (_: RuntimeException) {
    false
}

private const val PLAIN_HTTP = "http://"

private fun networksOf(context: Context): () -> Any {
    val connectivity = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager?
    return { networksNow(connectivity) }
}

@Suppress("DEPRECATION")
private fun networksNow(connectivity: ConnectivityManager?): Any = try {
    connectivity?.allNetworks?.let { it.toSet() to connectivity.activeNetwork } ?: UnreadableNetworks()
} catch (_: RuntimeException) {
    UnreadableNetworks()
}
