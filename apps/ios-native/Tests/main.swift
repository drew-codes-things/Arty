import Foundation

var failures = 0
var checks = 0

func expect(_ condition: Bool, _ name: String) {
    checks += 1
    if !condition {
        failures += 1
        print("FAIL: \(name)")
    }
}

func target(_ text: String) -> ServerTarget? {
    if case .success(let value) = parseServerAddress(text) { return value }
    return nil
}

func error(_ text: String) -> AddressError? {
    if case .failure(let value) = parseServerAddress(text) { return value }
    return nil
}

expect(target("arty.example.com")?.pageURL.absoluteString == "https://arty.example.com/ios/", "bare host gets https and /ios/")
expect(target("  https://arty.example.com/  ")?.origin == "https://arty.example.com", "trims and drops slash")
expect(target("https://arty.example.com/some/path?x=1#y")?.origin == "https://arty.example.com", "drops path query fragment")
expect(target("https://arty.example.com:8443")?.pageURL.absoluteString == "https://arty.example.com:8443/ios/", "keeps port")
expect(target("https://arty.example.com")?.warning == nil, "https has no warning")
expect(target("http://192.168.1.10:8081")?.warning == lanHttpWarning, "lan http warns")
expect(target("http://192.168.1.10:8081")?.pageURL.absoluteString == "http://192.168.1.10:8081/ios/", "lan http page")
expect(target("http://10.0.0.5")?.warning != nil, "10/8 is lan")
expect(target("http://172.16.0.1")?.warning != nil, "172.16 is lan")
expect(target("http://172.32.0.1") == nil, "172.32 is not lan")
expect(target("http://arty-server:8081")?.warning != nil, "single label host is lan")
expect(target("http://box.local")?.warning != nil, ".local is lan")
expect(error("http://example.com") == .plainHttpOverInternet, "public http refused")
expect(error("http://8.8.8.8") == .plainHttpOverInternet, "public ip http refused")
expect(error("http://010.8.8.8") == .plainHttpOverInternet, "leading zero refused")
expect(error("http://192.168.01.10") == .plainHttpOverInternet, "leading zero in lan refused")
expect(error("http://192.168.1.256") == .plainHttpOverInternet, "out of range part refused")
expect(error("http://box.lan") == .plainHttpOverInternet, ".lan http refused")
expect(target("https://box.lan")?.warning == nil, ".lan https fine")
expect(target("http://[::1]:8081")?.warning != nil, "ipv6 loopback is lan")
expect(error("http://[2001:db8::1]") == .plainHttpOverInternet, "public ipv6 http refused")
expect(isSameOrigin(scheme: "http", host: "[::1]", port: 8081, origin: "http://[::1]:8081"), "bracketed ipv6 compare")
expect(isSameOrigin(scheme: "http", host: "::1", port: 8081, origin: "http://[::1]:8081"), "unbracketed ipv6 compare")
expect(isSameOrigin(scheme: "http", host: "[::1]", port: 8081, origin: "http://[::1]:8081"), "bracketed both")
expect(!isSameOrigin(scheme: "http", host: "::2", port: 8081, origin: "http://[::1]:8081"), "other ipv6 differs")
expect(error("") == .empty, "empty refused")
expect(error("   ") == .empty, "blank refused")
expect(error("ftp://example.com") == .notWebAddress, "ftp refused")
expect(error("https://user@evil.example") == .hasUsername, "username refused")
expect(error("https://a.example@evil.example") == .hasUsername, "lookalike username refused")
expect(error("https://") != nil, "no host refused")

func scanned(_ text: String) -> ServerTarget? {
    if case .success(let value) = targetFromScannedCode(text) { return value }
    return nil
}

func scannedError(_ text: String) -> AddressError? {
    if case .failure(let value) = targetFromScannedCode(text) { return value }
    return nil
}

expect(scanned("{\"arty\":1,\"url\":\"https://arty.example.com\",\"key\":\"k\",\"id\":\"i\",\"secret\":\"s\"}")?.origin == "https://arty.example.com", "setup code v1 url")
expect(scanned("{\"arty\":2,\"url\":\"https://arty.example.com\",\"offer\":\"o\",\"code\":\"c\",\"home\":\"http://192.168.1.10:8081\"}")?.origin == "https://arty.example.com", "link code v2 url")
expect(scanned("https://arty.example.com")?.origin == "https://arty.example.com", "plain address in qr")
expect(scannedError("{\"arty\":3,\"url\":\"https://a.example\"}") == .newerSetupCode, "newer code")
expect(scannedError("{\"arty\":0,\"url\":\"https://a.example\"}") == .notASetupCode, "version zero")
expect(scannedError("{\"key\":\"k\"}") == .notASetupCode, "no version")
expect(scannedError("{not json") == .notASetupCode, "bad json")
expect(scannedError("{\"arty\":1,\"key\":\"k\"}") == .setupCodeWithoutAddress, "no url")
expect(scannedError("{\"arty\":1,\"url\":\"https://a.example@evil.example\"}") == .hasUsername, "scanned username")
expect(scannedError("{\"arty\":1,\"url\":\"http://example.com\"}") == .plainHttpOverInternet, "scanned public http")

let origin = "https://arty.example.com"
func url(_ text: String) -> URL { URL(string: text)! }
expect(isSameOrigin(url("https://arty.example.com/ios/"), as: origin), "same origin")
expect(isSameOrigin(url("https://ARTY.example.com:443/x"), as: origin), "default port and case")
expect(!isSameOrigin(url("http://arty.example.com/"), as: origin), "scheme differs")
expect(!isSameOrigin(url("https://arty.example.com:8443/"), as: origin), "port differs")
expect(!isSameOrigin(url("https://arty.example.com.evil.example/"), as: origin), "suffix host differs")
expect(!isSameOrigin(url("https://evil.example/arty.example.com"), as: origin), "path lookalike")
expect(isSameOrigin(scheme: "https", host: "arty.example.com", port: nil, origin: origin), "nil port is default")
expect(!isSameOrigin(scheme: nil, host: "arty.example.com", port: nil, origin: origin), "nil scheme")
expect(decideLink(url("https://arty.example.com/ios/"), origin: origin) == .loadInApp, "own page in app")
expect(decideLink(url("https://other.example/"), origin: origin) == .openInSafari, "other site in safari")
expect(decideLink(url("mailto:a@b.example"), origin: origin) == .openInSafari, "mailto external")
expect(decideLink(url("about:blank"), origin: origin) == .loadInApp, "about blank")
expect(decideLink(url("javascript:alert(1)"), origin: origin) == .refuse, "javascript refused")
expect(decideLink(url("file:///etc/passwd"), origin: origin) == .refuse, "file refused")

print("\(checks) checks, \(failures) failed")
exit(failures == 0 ? 0 : 1)
