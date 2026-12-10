package app.arty.ui

import android.annotation.SuppressLint
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.util.Log
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import app.arty.Connection
import app.arty.core.ArtyBoxGate
import app.arty.core.ArtyBoxLink
import app.arty.core.ArtyClient
import app.arty.core.ArtyConfig
import app.arty.core.HeldBodies
import java.io.ByteArrayInputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val LOG_TAG = "ArtyBox"
private const val NOT_SET_UP = "Arty isn't set up on this phone yet, so there is nowhere to open ArtyBox from."
private const val OPENING = "Opening ArtyBox..."
private const val BRIDGE_NAME = "ArtyBoxNative"
private const val PLAIN_HTTP = "http://"
private const val REQUEST_TIMEOUT_MS = 30_000
private const val CHAT_READ_TIMEOUT_MS = 120_000
private const val DEFAULT_MIME = "application/octet-stream"
private const val ERROR_MIME = "text/plain"
private const val FIRST_ERROR_STATUS = 400
private const val GET = "GET"
private const val POST = "POST"
private const val LOST_BODY = "ArtyBox's message did not reach the app. Try again."
private const val FETCH_FAILED = "The app could not reach Arty for ArtyBox."

@Composable
fun ArtyBoxScreen() {
    val context = LocalContext.current
    val config = remember { Connection.current(context) }
    var ready by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf("") }
    if (config == null) return EmptyState(NOT_SET_UP)
    val gate = remember(config) {
        ArtyBoxGate(
            needsProof = config.baseUrl.trim().startsWith(PLAIN_HTTP, ignoreCase = true),
            prove = { ArtyClient(config).confirmBrainBeforeSharingKey() },
        )
    }
    val showGateProblem = { problem = gate.problem.orEmpty() }
    LaunchedEffect(gate) {
        val proven = withContext(Dispatchers.IO) { gate.confirm() }
        if (proven) ready = true else showGateProblem()
    }
    when {
        problem.isNotEmpty() -> EmptyState(problem)
        !ready -> EmptyState(OPENING)
        else -> ArtyBoxWebView(config, gate, onGateClosed = showGateProblem)
    }
}

@Composable
private fun WatchNetwork(gate: ArtyBoxGate, onGateClosed: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    DisposableEffect(gate) {
        val connectivity = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val callback = NetworkWatch(connectivity.activeNetwork, gate, scope, onGateClosed)
        connectivity.registerDefaultNetworkCallback(callback)
        onDispose { connectivity.unregisterNetworkCallback(callback) }
    }
}

private class NetworkWatch(
    @Volatile private var current: Network?,
    private val gate: ArtyBoxGate,
    private val scope: CoroutineScope,
    private val onGateClosed: () -> Unit,
) : ConnectivityManager.NetworkCallback() {
    override fun onAvailable(network: Network) {
        if (network == current) return
        current = network
        gate.networkChanged()
        scope.launch {
            val proven = withContext(Dispatchers.IO) { gate.mayShareKey() }
            if (!proven) onGateClosed()
        }
    }

    override fun onLost(network: Network) {
        if (network == current) current = null
        gate.networkChanged()
    }
}

private class BodyBridge(private val held: HeldBodies) {
    @JavascriptInterface
    fun holdBody(body: String): String = held.hold(body)
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun ArtyBoxWebView(config: ArtyConfig, gate: ArtyBoxGate, onGateClosed: () -> Unit) {
    val scope = rememberCoroutineScope()
    val held = remember(config) { HeldBodies() }
    WatchNetwork(gate, onGateClosed)
    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { context ->
            WebView(context).apply {
                settings.javaScriptEnabled = true
                settings.domStorageEnabled = true
                settings.allowFileAccess = false
                settings.allowContentAccess = false
                settings.setSupportMultipleWindows(false)
                settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                settings.cacheMode = WebSettings.LOAD_NO_CACHE
                addJavascriptInterface(BodyBridge(held), BRIDGE_NAME)
                webViewClient = ArtyBoxClient(config, gate, held) { scope.launch { onGateClosed() } }
                loadUrl(ArtyBoxLink.url(config))
            }
        },
        onRelease = { webView ->
            webView.stopLoading()
            webView.removeJavascriptInterface(BRIDGE_NAME)
            webView.destroy()
        },
    )
}

private class ArtyBoxClient(
    private val config: ArtyConfig,
    private val gate: ArtyBoxGate,
    private val held: HeldBodies,
    private val onGateClosed: () -> Unit,
) : WebViewClient() {
    private val page = ArtyBoxLink.page(config)

    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
        !ArtyBoxLink.staysOnArtyBox(page, request.url.toString())

    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val target = request.url.toString()
        val extra = ArtyBoxLink.headersFor(config, page, target)
        if (extra.isEmpty()) return null
        if (!gate.mayShareKey()) {
            onGateClosed()
            return errorResponse(gate.problem.orEmpty())
        }
        val body = when (request.method) {
            GET -> null
            POST -> held.take(heldBodyId(request)) ?: return errorResponse(LOST_BODY)
            else -> return null
        }
        return try {
            fetchWithHeaders(target, request, extra, body)
        } catch (error: Exception) {
            Log.w(LOG_TAG, "could not fetch ${ArtyBoxLink.logPath(target)}: ${error.javaClass.simpleName}")
            errorResponse(FETCH_FAILED)
        }
    }

    private fun heldBodyId(request: WebResourceRequest): String? =
        request.requestHeaders.entries.firstOrNull { it.key.equals(ArtyBoxLink.HELD_BODY_HEADER, ignoreCase = true) }?.value

    private fun fetchWithHeaders(target: String, request: WebResourceRequest, extra: Map<String, String>, body: String?): WebResourceResponse {
        val connection = URL(target).openConnection() as HttpURLConnection
        connection.connectTimeout = REQUEST_TIMEOUT_MS
        connection.readTimeout = if (body == null) REQUEST_TIMEOUT_MS else CHAT_READ_TIMEOUT_MS
        connection.instanceFollowRedirects = false
        connection.requestMethod = request.method
        val sent = request.requestHeaders.filterKeys { !it.equals(ArtyBoxLink.HELD_BODY_HEADER, ignoreCase = true) }
        (sent + extra).forEach { (name, value) -> connection.setRequestProperty(name, value) }
        if (body != null) {
            connection.doOutput = true
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        val status = connection.responseCode
        if (ArtyBoxLink.passableStatus(status) != status) {
            Log.w(LOG_TAG, "Arty answered $status for ${ArtyBoxLink.logPath(target)}, not passed to the page")
            connection.disconnect()
            return errorResponse("Arty answered HTTP $status, which ArtyBox cannot follow.")
        }
        val stream: InputStream = (if (status >= FIRST_ERROR_STATUS) connection.errorStream else connection.inputStream) ?: emptyStream()
        val contentType = connection.contentType.orEmpty().substringBefore(';').trim().ifEmpty { DEFAULT_MIME }
        val headers = connection.headerFields.filterKeys { it != null }.mapValues { it.value.last() }
        return WebResourceResponse(contentType, connection.contentEncoding, status, ArtyBoxLink.reasonPhrase(connection.responseMessage, status), headers, stream)
    }

    private fun errorResponse(message: String): WebResourceResponse = WebResourceResponse(
        ERROR_MIME,
        Charsets.UTF_8.name(),
        ArtyBoxLink.BAD_GATEWAY,
        ArtyBoxLink.reasonPhrase(null, ArtyBoxLink.BAD_GATEWAY),
        emptyMap(),
        message.byteInputStream(Charsets.UTF_8),
    )

    private fun emptyStream(): InputStream = ByteArrayInputStream(ByteArray(0))
}
