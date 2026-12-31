package android.net

class Network

open class ConnectivityManager {
    var activeNetwork: Network? = null
    open var allNetworks: Array<Network>? = emptyArray()
}
