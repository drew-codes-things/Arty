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

expect(target("arty.example.com")?.origin == "https://arty.example.com", "bare host gets https")
expect(target("  https://arty.example.com/  ")?.origin == "https://arty.example.com", "trims and drops slash")
expect(target("https://arty.example.com/some/path?x=1#y")?.origin == "https://arty.example.com", "drops path query fragment")
expect(target("https://arty.example.com:8443")?.origin == "https://arty.example.com:8443", "keeps port")
expect(target("https://arty.example.com")?.warning == nil, "https has no warning")
expect(target("http://192.168.7.10:8081")?.warning == lanHttpWarning, "lan http warns")
expect(target("http://192.168.7.10:8081")?.origin == "http://192.168.7.10:8081", "lan http origin")
expect(target("http://10.0.0.5")?.warning != nil, "10/8 is lan")
expect(target("http://172.16.0.1")?.warning != nil, "172.16 is lan")
expect(target("http://172.32.0.1") == nil, "172.32 is not lan")
expect(target("http://arty-server:8081")?.warning != nil, "single label host is lan")
expect(target("http://box.local")?.warning != nil, ".local is lan")
expect(error("http://example.com") == .plainHttpOverInternet, "public http refused")
expect(error("http://8.8.8.8") == .plainHttpOverInternet, "public ip http refused")
expect(error("http://010.8.8.8") == .plainHttpOverInternet, "leading zero refused")
expect(error("http://192.168.01.10") == .plainHttpOverInternet, "leading zero in lan refused")
expect(error("http://192.168.7.256") == .plainHttpOverInternet, "out of range part refused")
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

for odd in ["134744072", "0x08080808", "010", "0", "0x", "8.8", "127.1", "0x8.8.8.8", "8.8.8.8.", "evil\u{3002}com", "\u{FF11}\u{FF13}\u{FF14}", "bad!name", "fc::1", "fd:1::1", "[::ffff:8.8.8.8]", ""] {
    expect(!isLocalNetworkHost(odd), "\(odd) is not a host at home")
}
for home in ["localhost", "arty-server", "arty_box", "0xbeef-box", "10box", "box.local", "192.168.7.10", "[::1]", "fe80::1", "fc00::1", "fdab:1::1"] {
    expect(isLocalNetworkHost(home), "\(home) is a host at home")
}
expect(error("http://134744072") == .plainHttpOverInternet, "an address as one number refused")
expect(error("http://0x08080808:8081") == .plainHttpOverInternet, "an address in hex refused")

func scanned(_ text: String) -> ServerTarget? {
    if case .success(let value) = targetFromScannedCode(text) { return value }
    return nil
}

func scannedError(_ text: String) -> AddressError? {
    if case .failure(let value) = targetFromScannedCode(text) { return value }
    return nil
}

expect(scanned("{\"arty\":1,\"url\":\"https://arty.example.com\",\"key\":\"k\",\"id\":\"i\",\"secret\":\"s\"}")?.origin == "https://arty.example.com", "setup code v1 url")
expect(scanned("{\"arty\":2,\"url\":\"https://arty.example.com\",\"offer\":\"o\",\"code\":\"c\",\"home\":\"http://192.168.7.10:8081\"}")?.origin == "https://arty.example.com", "link code v2 url")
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
expect(isSameOrigin(url("https://arty.example.com/v1/"), as: origin), "same origin")
expect(isSameOrigin(url("https://ARTY.example.com:443/x"), as: origin), "default port and case")
expect(!isSameOrigin(url("http://arty.example.com/"), as: origin), "scheme differs")
expect(!isSameOrigin(url("https://arty.example.com:8443/"), as: origin), "port differs")
expect(!isSameOrigin(url("https://arty.example.com.evil.example/"), as: origin), "suffix host differs")
expect(!isSameOrigin(url("https://evil.example/arty.example.com"), as: origin), "path lookalike")
expect(isSameOrigin(scheme: "https", host: "arty.example.com", port: nil, origin: origin), "nil port is default")
expect(!isSameOrigin(scheme: nil, host: "arty.example.com", port: nil, origin: origin), "nil scheme")

expect(mayWatchThroughCamera(scheme: appScheme, isMainFrame: true, isCameraOnly: true), "the app's own page may use the camera")
expect(!mayWatchThroughCamera(scheme: "https", isMainFrame: true, isCameraOnly: true), "a web page may not use the camera")
expect(!mayWatchThroughCamera(scheme: appScheme, isMainFrame: false, isCameraOnly: true), "a frame may not use the camera")
expect(!mayWatchThroughCamera(scheme: appScheme, isMainFrame: true, isCameraOnly: false), "the page may not use the microphone")

func opens(_ text: String, main: Bool = true) -> LinkDecision { decideLink(url(text), isMainFrame: main) }
expect(opens(appPageAddress) == .loadInApp, "own page in app")
expect(opens("arty-app://app/?x=1") == .loadInApp, "own page by its folder")
expect(opens(appPageAddress, main: false) == .refuse, "no frames, even of the own page")
expect(opens("arty-app://other/index.html") == .refuse, "other host of the own scheme")
expect(opens("arty-app://app/js/app.js") == .refuse, "a script is not a page")
expect(opens("arty-app://app/v1/tasks") == .refuse, "an API path is not a page")
for outside in ["https://other.example/", "http://192.168.7.10:8081/ios/", "mailto:a@b.example", "tel:123", "sms:&body=hi"] {
    expect(opens(outside) == .openOutside, "\(outside) opens outside")
    expect(opens(outside, main: false) == .refuse, "\(outside) is refused in a frame")
}

expect(isCancelledLoad(domain: NSURLErrorDomain, code: NSURLErrorCancelled), "a cancelled load is no failure")
expect(isCancelledLoad(domain: "WebKitErrorDomain", code: 102), "a load the link rules stopped is no failure")
expect(!isCancelledLoad(domain: NSURLErrorDomain, code: NSURLErrorTimedOut), "a load that ran out of time is a failure")
expect(!isCancelledLoad(domain: "WebKitErrorDomain", code: 101), "an address that can't be shown is a failure")
expect(!isCancelledLoad(domain: NSURLErrorDomain, code: 102), "the code of WebKit counts only with its own domain")
expect(!isCancelledLoad(domain: "WebKitErrorDomain", code: NSURLErrorCancelled), "the code of a cancelled load counts only with its own domain")
for refused in ["javascript:alert(1)", "file:///etc/passwd", "about:blank", "data:text/html,x", "blob:arty-app://app/1", "arty-box://app/artybox/"] {
    expect(opens(refused) == .refuse, "\(refused) refused")
}
expect(mayUseBridge(scheme: "arty-app", host: "app", isMainFrame: true), "own page uses the bridge")
expect(!mayUseBridge(scheme: "arty-app", host: "app", isMainFrame: false), "a frame does not")
expect(!mayUseBridge(scheme: "https", host: "app", isMainFrame: true), "a web page does not")
expect(!mayUseBridge(scheme: "arty-box", host: "app", isMainFrame: true), "ArtyBox does not")
expect(!mayUseBridge(scheme: "arty-app", host: "", isMainFrame: true), "no host does not")

expect(bundledFile(for: "/") == "index.html", "start page")
expect(bundledFile(for: "/js/vendor/jsQR.js") == "js/vendor/jsQR.js", "nested script")
expect(bundledFile(for: "/fonts/plex_sans_regular.ttf") == "fonts/plex_sans_regular.ttf", "font")
for hidden in ["/Info.plist", "/js/../Info.plist", "/js/", "/js", "js/app.js", "/js//app.js", "/js/.hidden", "/Assets.car", "/js/a%2Fb.js", ""] {
    expect(bundledFile(for: hidden) == nil, "\(hidden) is not served")
}
expect(contentType(ofFile: "js/app.js").hasPrefix("text/javascript"), "module type")
expect(contentType(ofFile: "x.bin") == "application/octet-stream", "unknown type")
expect(!appPagePolicy.contains("http"), "the page's policy allows no web address")
let webRules = (try? JSONSerialization.jsonObject(with: Data(blockWebContentRules.utf8))) as? [[String: Any]]
expect(webRules?.count == 3 && !blockWebContentRules.contains("|"), "the rules against web content are rules WebKit can read")
expect(sharedFileId(inPath: "/shared/6F9619FF-8B86-D011-B42D-00C04FC964FF") != nil, "shared file id")
expect(sharedFileId(inPath: "/shared/../key") == nil, "shared id is a plain id")

func request(_ changes: [String: Any]) -> PageRequest? {
    PageRequest(["id": "r0011223344556677-1", "method": "GET", "path": "/v1/tasks?limit=50"].merging(changes) { $1 })
}
expect(request([:])?.path == "/v1/tasks?limit=50", "plain call")
expect(request(["path": "/arty-files/a/b/c%20d.pdf"]) != nil, "file with a space in its name")
for bad in ["https://evil.example/", "//evil.example/v1/", "/v1/../link/phone/begin", "/v1/%2e%2e/health", "/v1/a%2Fb", "/v1/a\\b", "/v1/x#y", "/v1/a b",
            "/v1/a\r\nHost: x", "/ios/", "/link/phone/begin", "/health", "/v1//x", "@evil.example/v1/", ""] {
    expect(request(["path": bad]) == nil, "\(bad) refused")
}
expect(request(["method": "CONNECT"]) == nil, "unknown method refused")
expect(request(["id": ""]) == nil, "no id refused")
for bad in ["r1", "r0011223344556677", "../r0011223344556677-1", "r0011223344556677-1/..", "r0011223344556677-1234567890123", "r001122334455667G-1"] {
    expect(!isRequestId(bad) && request(["id": bad]) == nil, "id \(bad) refused")
}
let owned = Credentials(key: "k", accessId: "i", accessSecret: "s")
let accessPair = ["CF-Access-Client-Id": "i", "CF-Access-Client-Secret": "s"]
expect(credentialHeaders(owned, for: .withKey, isPlainHttp: true) == accessPair.merging(["Authorization": "Bearer k"]) { $1 }, "a call has the key and the access pair")
expect(credentialHeaders(owned, for: .provenServer, isPlainHttp: false) == accessPair, "a file over https passes the access page without the key")
expect(credentialHeaders(owned, for: .provenServer, isPlainHttp: true).isEmpty, "a file at home carries nothing")
expect(credentialHeaders(owned, for: .open, isPlainHttp: true).isEmpty, "the question who the server is carries nothing")
expect(credentialHeaders(Credentials(key: "k", accessId: "", accessSecret: ""), for: .withKey, isPlainHttp: false) == ["Authorization": "Bearer k"], "no access pair, no access headers")
let passed = request(["headers": ["Authorization": "Bearer x", "CF-Access-Client-Id": "x", "Host": "x", "Cookie": "x", "X-Filename": "a.txt", "Accept": "a\r\nb"]])
expect(passed?.headers == ["X-Filename": "a.txt"], "only harmless headers pass")
expect(request([:])?.typedKey == nil && request(["typedKey": "typed"])?.typedKey == "typed", "a key typed on a page goes with that call")
for bad in ["", "a b", "a\r\nHost: x", "caf\u{E9}"] { expect(request(["typedKey": bad]) == nil, "no key can be \(bad)") }
expect(credentialsToSend(owned, typedKey: "typed") == Credentials(key: "typed", accessId: "i", accessSecret: "s") && credentialsToSend(owned, typedKey: nil) == owned, "a typed key takes the place of the key alone")
expect(headersForPage(["Set-Cookie": "a", "Content-Type": "image/png", "Server": "x"]) == ["Content-Type": "image/png"], "only harmless headers come back")
expect(request(["headers": ["X-Arty-Pc-Session": "s1"]])?.headers == ["X-Arty-Pc-Session": "s1"], "the session of Arty's PC goes along")
expect(headersForPage(["X-Arty-Pc-Picture": "m1", "Server": "x"]) == ["X-Arty-Pc-Picture": "m1"], "the mark of its picture comes back")
expect(serverURL(origin: "http://[::1]:8081", path: "/v1/tasks")?.absoluteString == "http://[::1]:8081/v1/tasks", "address of a call")
expect(serverURL(origin: "https://arty.example.com", path: "@evil.example/") == nil, "path can't change the host")
expect(serverURL(origin: "https://arty.example.com", path: ".evil.example/v1/") == nil, "path can't lengthen the host")
expect(redirectFailure(location: "https://team.cloudflareaccess.com/cdn-cgi/access/login").reason == .accessLapsed, "access page")
expect(redirectFailure(location: "/cdn-cgi/access/login/x").reason == .accessLapsed, "access path")
expect(redirectFailure(location: "https://evil.example/").reason == .notArty, "other redirect")
expect(redirectFailure(location: "https://cloudflareaccess.com.evil.example/").reason == .notArty, "lookalike access host")
expect(redirectFailure(location: nil).reason == .notArty, "redirect to nowhere")
expect(connectionFailure(URLError(.cannotConnectToHost)).neverSent, "no connection was never sent")
expect(!connectionFailure(URLError(.timedOut)).neverSent, "a time-out may have arrived")
expect(!connectionFailure(URLError(.networkConnectionLost)).neverSent, "a lost connection may have arrived")

let nonce = "00112233445566778899aabbccddeeff"
func proofBody(_ proofs: [String]) -> Data { try! JSONSerialization.data(withJSONObject: ["proofs": proofs]) }
let rightProof = hexText(hmacSHA256(key: Array("brain-key".utf8), Array("arty-identity:\(nonce)".utf8)))
expect(rightProof == "9f8bc84bc281aab1bd3646db8345d8071867e8b86b8ecc158cc0ab7f77d4e9e5", "proof is what the brain makes")
expect(identityFailure(status: 200, body: proofBody(["x", rightProof]), key: "brain-key", nonce: nonce) == nil, "proven")
expect(identityFailure(status: 200, body: proofBody(["a1eda12c56bdda34715b0b621ee13a8a693266c7baaf84a5d74774f1bd9b9e6e"]), key: "brain-key", nonce: nonce) == nil, "proven by the stored form of a phone's key")
expect(identityFailure(status: 200, body: proofBody([rightProof]), key: "other", nonce: nonce)?.reason == .notArty, "wrong key")
expect(identityFailure(status: 200, body: Data("hello".utf8), key: "brain-key", nonce: nonce)?.reason == .notArty, "no proof")
expect(identityFailure(status: 404, body: Data(), key: "brain-key", nonce: nonce)?.reason == .tooOld, "too old")
expect(identityFailure(status: 502, body: Data(), key: "brain-key", nonce: nonce)?.reason == .unreachable, "server down")
var memory = IdentityMemory()
let start = Date(timeIntervalSince1970: 1000)
expect(!memory.isFresh(at: start), "nothing proven yet")
memory.proven(at: start)
expect(memory.isFresh(at: start + 299) && !memory.isFresh(at: start + 300) && !memory.isFresh(at: start - 1), "a proof lasts five minutes")
memory.forget()
expect(!memory.isFresh(at: start), "forgotten")

func setup(_ text: String) -> SetupCode? { try? readSetupCode(text).get() }
let address = target("https://arty.example.com")!
let keysCode = "{\"arty\":1,\"url\":\"https://arty.example.com\",\"key\":\" k1 \",\"id\":\"i\",\"secret\":\"s\"}"
expect(setup(keysCode) == .keys(address, Credentials(key: "k1", accessId: "i", accessSecret: "s")), "setup code with keys")
expect(setup("https://arty.example.com") == .address(address), "address alone")
expect(setup("{\"arty\":1,\"url\":\"https://arty.example.com\",\"key\":\"k\",\"id\":\"i\"}") == nil, "half an access pair")
expect(setup("{\"arty\":1,\"url\":\"https://arty.example.com\"}") == nil, "no key")
let linkText = "{\"arty\":2,\"url\":\"https://arty.example.com\",\"offer\":\"offer-123\",\"code\":\"\(nonce)\",\"home\":\"http://192.168.7.10:8081\"}"
expect(setup(linkText) == .link(address, LinkOffer(offer: "offer-123", code: nonce, homeAddress: "http://192.168.7.10:8081")), "link code")
expect(setup(linkText.replacingOccurrences(of: nonce, with: "abc")) == nil, "damaged link code")
expect((try? checkedCredentials(key: "a\r\nb", accessId: "", accessSecret: "").get()) == nil, "a key can't add a header")

let vectorFile = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("../../ios/tests/fixtures/phone_link_vectors.json")
let vectors = (try! JSONSerialization.jsonObject(with: Data(contentsOf: vectorFile))) as! [String: Any]
func vector(_ name: String) -> String { vectors[name] as! String }
let linkOffer = LinkOffer(offer: "offer-123", code: vector("code"), homeAddress: "")
let phoneSecret = limbs(fromBigEndian: LinkMath.bytes(fromHex: vector("phone_secret_hex"))!, count: 64)
let link = PhoneLink(offer: linkOffer, secret: phoneSecret)
expect(hexText(bigEndianBytes(LinkMath.phoneBlind)) == vector("blind_phone_hex"), "phone blind")
expect(hexText(bigEndianBytes(LinkMath.artyBlind)) == vector("blind_arty_hex"), "arty blind")
expect(link.share == vector("phone_share"), "phone share")
let begun: [String: Any] = ["session": "s1", "share": vector("arty_share"), "proof": vector("arty_proof")]
let agreed = (try? link.agreedKey(begun: begun)) ?? []
expect(hexText(agreed) == vector("key_hex"), "agreed key")
expect(link.finishBody(begun: begun, key: agreed)["proof"] as? String == vector("phone_sealing_proof"), "finish proof")
expect(LinkMath.deviceKey(agreed) == vector("device_key"), "device key")
let sealedAccess = ["linked": true, "sealed_access": vector("sealed_access")] as [String: Any]
expect((try? link.credentials(finished: sealedAccess, key: agreed)) == Credentials(key: vector("device_key"), accessId: "client-id.access", accessSecret: "client-secret-for-test"), "sealed access")
expect((try? link.credentials(finished: ["linked": true], key: agreed))?.hasAccess == false, "home link has no access pair")
expect((try? link.credentials(finished: ["access": ["id": "a", "secret": "b"]], key: agreed)) == nil, "access in the clear refused")
let changed = String(vector("sealed_access").dropLast(1)) + (vector("sealed_access").hasSuffix("0") ? "1" : "0")
expect((try? link.credentials(finished: ["sealed_access": changed], key: agreed)) == nil, "changed seal refused")
expect((try? link.agreedKey(begun: begun.merging(["proof": vector("phone_proof")]) { $1 })) == nil, "wrong proof refused")
for good in vectors["shares_in_group"] as! [String] { expect((try? LinkMath.element(good)) != nil, "share in the group") }
for bad in vectors["shares_refused"] as! [String] { expect((try? LinkMath.element(bad)) == nil, "share outside the group") }
let highest = LinkMath.secret(fromRandom: [UInt8](repeating: 255, count: 288))
expect(highest != Limbs(repeating: 0, count: 64) && !isAtLeast(highest, LinkMath.order), "a secret is between one and the order")
expect(LinkMath.secret(fromRandom: [UInt8](repeating: 0, count: 288)) == LinkMath.one, "a secret is never nothing")

func news(_ items: [[String: Any]], known: Int? = 5, quiet: Set<String> = []) -> NewsCheck {
    readNews(["announcements": items, "last": items.compactMap { $0["id"] as? Int }.max() ?? 5], known: known, quiet: quiet)
}
let question: [String: Any] = ["id": 6, "kind": "approval", "title": "Restart?", "message": "Restart the media server", "task_id": 9, "category": "approvals"]
let mail: [String: Any] = ["id": 7, "kind": "info", "title": "Mail", "message": "From the school", "category": "email", "task_id": NSNull()]
expect(news([question, mail]).toShow.map(\.id) == [6, 7], "new ones show")
expect(news([question, mail], known: nil) == NewsCheck(last: 7, toShow: [], answeredTasks: []), "the first check only learns")
expect(news([question, mail], known: 6).toShow.map(\.id) == [7], "old ones don't show again")
expect(news([question, mail], quiet: ["email"]).toShow.map(\.id) == [6], "a switched-off kind stays silent")
expect(news([question, ["id": 8, "kind": "answered", "task_id": 9]]) == NewsCheck(last: 8, toShow: [], answeredTasks: [9]), "an answered question is not asked")
expect(news([], known: 12).last == 12, "last never goes back")
expect(noticeText(for: Announcement(question)!) == .hidden, "a question's words stay off the lock screen")
expect(noticeText(for: Announcement(mail)!) == NoticeText(title: "Mail", body: "From the school"), "other news is shown")
expect(Announcement(question)!.asksForAnswer && !Announcement(mail)!.asksForAnswer, "only questions get buttons")
expect(Announcement(["id": 1, "kind": "alert"])!.category == "server", "older server's kinds")
expect(Announcement(["kind": "alert"]) == nil, "no id")
expect(replyPreview(String(repeating: "word ", count: 30)).count <= 60, "short preview")
expect(replyPreview("Hi\n<phone-action>{\"kind\":\"camera\"}</phone-action>") == "Hi", "preview without actions")

let announced: [String: Any] = ["id": 8, "kind": "check_in", "title": "Your check-in is ready", "message": "Open it.", "category": "arty", "check_in": 3]
let ready = WaitingCheckIn(id: 3, due: 500, title: "Your check-in is ready", isPastDue: false)
let late = WaitingCheckIn(id: 3, due: 500, title: "A check-in is past due", isPastDue: true)
let readyEntry: [String: Any] = ["id": 3, "due": 500.0, "title": "Your check-in is ready", "phase": "ready"]
expect(readWaitingCheckIns(["waiting": [readyEntry, ["id": 4]]]) == [ready], "what waits is read, half an entry is not")
expect(checkInNotice(for: Announcement(announced)!, waiting: [ready])?.isSilent == false, "a ready one makes a sound")
expect(checkInNotice(for: Announcement(announced)!, waiting: [late]) == CheckInNotice(text: NoticeText(title: "A check-in is past due", body: "Open it."), entry: late, isSilent: true), "a past-due one is quiet")
expect(checkInNotice(for: Announcement(announced)!, waiting: []) == nil, "one that was answered is not shown")
expect(checkInNotice(for: Announcement(announced)!, waiting: nil)?.entry == nil, "no buttons when it can't be looked up")
expect(callReport(isInCall: true)["calls"] as? Bool == false && callReport(isInCall: true)["in_call"] as? Bool == true, "the iPhone never says that it can ring")

var call = CallState()
expect(call.hear("what's the", isWhole: false) == .show("what's the"), "partial words show")
expect(call.hear("  ", isWhole: true) == .none && call.phase == .listening, "silence is not sent")
expect(call.hear("What's the weather", isWhole: true) == .send("What's the weather") && call.phase == .thinking, "whole sentence is sent")
expect(call.hear("hello", isWhole: true) == .none, "nothing is sent while Arty thinks")
call.speak("It is dry today and rather cold.")
expect(call.hear("it is dry today", isWhole: false) == .none && call.phase == .speaking, "Arty's own voice does not stop it")
expect(call.hear("dry today and what about tomorrow", isWhole: false) == .stopSpeaking && call.phase == .listening, "talking over stops it")
expect(call.hear("dry today and what about tomorrow", isWhole: true) == .send("what about tomorrow"), "the echo is not sent")
call.speak("Rain.")
expect(call.hear("stop", isWhole: false) == .stopSpeaking, "one word is enough to stop it")
expect(call.hear("stop", isWhole: true) == .send("stop"), "the word is sent")
call.speak("Fine.")
call.setMuted(true)
expect(call.phase == .speaking && call.hear("hello there you", isWhole: false) == .none, "muted hears nothing but Arty goes on")
call.finishedTurn()
expect(call.phase == .muted, "then it stays muted")
call.setMuted(false)
expect(call.phase == .listening && call.interrupt() == .none, "nothing to interrupt")
call.speak("Again.")
expect(call.interrupt() == .stopSpeaking && call.phase == .listening, "a tap interrupts")

var answer = SpokenAnswer()
expect(answer.newWords(in: "One.") == "One.", "first sentence")
expect(answer.newWords(in: "One.") == nil, "nothing new")
expect(answer.newWords(in: "") == nil, "a missed poll changes nothing")
expect(answer.newWords(in: "One. Two.") == "Two.", "next sentence")
expect(answer.newWords(in: "Sorry, three.") == "Sorry, three.", "words taken back are replaced")

var waiting = SpokenAnswer()
expect(waiting.newBusyLine(nil) == nil, "nothing to say yet")
expect(waiting.newBusyLine(BusyLine(id: 1, text: "Reading.")) == "Reading.", "a busy line breaks the silence")
expect(waiting.newBusyLine(BusyLine(id: 1, text: "Reading.")) == nil, "each line once")
expect(waiting.newWords(in: "One.") == "One." && waiting.newBusyLine(BusyLine(id: 2, text: "Still.")) == nil, "no busy line after the answer has begun")

var patient = CallState()
_ = patient.hear("What's on today?", isWhole: true)
patient.speakWhileThinking("Looking at your calendar.")
expect(patient.phase == .thinking && patient.hear("looking at your calendar", isWhole: true) == .none, "a busy line is no answer")
patient.speak("Nothing.")
expect(patient.hear("looking at your calendar", isWhole: false) == .none, "the echo of a busy line does not stop the answer")

let callBody: [String: Any] = ["model": "Arty", "client": "ios", "messages": [["role": "system", "content": "call"], ["role": "user", "content": "old"], ["role": "assistant", "content": "reply"]]]
var talk = CallTalk(chat: "c1", body: callBody)!
for turn in 0..<10 { talk.keep(said: "q\(turn)", answer: "a\(turn)") }
let sent = talk.body(asking: "now", turnId: "t1", at: start)
let roles = (sent["messages"] as! [[String: Any]]).map { $0["role"] as! String }
expect(roles.prefix(2) == ["system", "user"] && roles.last == "user" && roles.count <= 15, "instructions stay first and the history is short")
expect((sent["messages"] as! [[String: Any]]).last?["content"] as? String == "now" && sent["turn_id"] as? String == "t1", "the question comes last")
let checkInBody: [String: Any] = ["model": "Arty", "messages": [["role": "system", "content": "call"], ["role": "assistant", "content": "How was your day?"]]]
let checkInRoles = (CallTalk(chat: "c2", body: checkInBody)!.body(asking: "Fine", turnId: "t2", at: start)["messages"] as! [[String: Any]]).map { $0["role"] as! String }
expect(checkInRoles == ["system", "assistant", "user"], "a call keeps the question a check-in began with")
expect(CallTalk(chat: "", body: callBody) == nil && CallTalk(chat: "c", body: [:]) == nil, "half a call is refused")
expect(readJob(["status": "running", "speech": "One."]) == .running(speech: "One."), "running job")
let line: [String: Any] = ["id": 2, "text": "Reading."]
expect(readJob(["status": "running", "busy_line": line]) == .running(speech: "", busyLine: BusyLine(id: 2, text: "Reading.")), "busy job")
expect(readJob(["status": "running", "busy_line": line, "speech": "One."]) == .running(speech: "One."), "never a busy line with the answer")
expect(readJob(["status": "running", "busy_line": line, "partial": "Hal"]) == .running(speech: ""), "nor after it has begun")
expect(readJob(["status": "done", "answer": "**A**", "speech": "A"]) == .done(answer: "**A**", speech: "A"), "done job")
expect(readJob(["status": "done", "answer": "A"]) == .done(answer: "A", speech: "A"), "done job without speech")
expect(readJob(["status": "error", "error": "off"]) == .failed("Arty hit an error: off"), "failed job")

let stopPath = "/v1/chat/turns/0f0e0d0c-0b0a-4908-8706-050403020100/stop"
expect(artyBoxAccess(method: "GET", path: "/artybox/app.js", hasQuery: true) == .file, "ArtyBox file")
expect(artyBoxAccess(method: "POST", path: "/artybox/app.js", hasQuery: false) == .refuse, "files are only read")
expect(artyBoxAccess(method: "POST", path: "/v1/chat/completions", hasQuery: false) == .keyed, "ArtyBox chat")
expect(artyBoxAccess(method: "GET", path: "/v1/artybox/characters/0123456789abcdef", hasQuery: false) == .keyed, "one character")
expect(artyBoxAccess(method: "GET", path: "/v1/artybox/jobs", hasQuery: false) == .keyed, "job list")
expect(artyBoxAccess(method: "POST", path: stopPath, hasQuery: false) == .keyed, "stop")
for (method, path, hasQuery) in [("GET", "/v1/artybox/jobs", true), ("POST", "/v1/artybox/jobs", false), ("GET", stopPath, false), ("GET", "/v1/memory", false),
                                 ("GET", "/artybox/../v1/memory", false), ("GET", "/v1/artybox/characters/XYZ", false), ("POST", stopPath.uppercased(), false)] {
    expect(artyBoxAccess(method: method, path: path, hasQuery: hasQuery) == .refuse, "\(method) \(path) refused")
}
let addonList = "/v1/artybox/addons"
let oneAddon = "\(addonList)/0123456789abcdef"
for path in [addonList, oneAddon] {
    expect(artyBoxAccess(method: "GET", path: path, hasQuery: false) == .keyed, "\(path) is keyed")
    expect(artyBoxAccess(method: "GET", path: path, hasQuery: true) == .refuse, "\(path) with a query refused")
    for method in ["POST", "PUT", "PATCH", "DELETE", "HEAD", "get"] {
        expect(artyBoxAccess(method: method, path: path, hasQuery: false) == .refuse, "\(method) \(path) refused")
    }
    for near in ["\(path)/", "\(path)/x", "\(path)x", path.uppercased()] {
        expect(artyBoxAccess(method: "GET", path: near, hasQuery: false) == .refuse, "\(near) refused")
    }
}
for (method, path) in [("GET", "/v1/artybox/memory"), ("GET", "/v1/artybox/memory/facts"), ("POST", "/v1/artybox/memory/undo"),
                       ("DELETE", "/v1/artybox/memory/facts/0123456789abcdef0123456789abcdef")] {
    expect(artyBoxAccess(method: method, path: path, hasQuery: false) == .refuse, "the memory panel is not for this app: \(method) \(path)")
}
expect(artyBoxHeaders(["Accept": "*/*", "X-ArtyBox-Own-Page": "1", "If-Match": "\"v\"", "X-Other": "1"]) == ["Accept": "*/*", "X-ArtyBox-Own-Page": "1"], "ArtyBox says it is the owner's page")
expect(artyBoxHeaders(["x-artybox-own-page": "yes"]).isEmpty, "no other mark is passed on")
expect(passableHeaders(["X-ArtyBox-Own-Page": "1"]).isEmpty, "only ArtyBox may say it is the owner's page")
expect(ArtyBoxAccess.file.keyUse == .provenServer && ArtyBoxAccess.keyed.keyUse == .withKey, "ArtyBox's files come from the proven server without the key")
expect(passableStatus(302) == 502 && passableStatus(200) == 200 && passableStatus(999) == 502, "statuses for ArtyBox")
expect(isArtyBoxPage(url(artyBoxAddress)) && !isArtyBoxPage(url(appPageAddress)), "ArtyBox's own page")
expect(VoiceReply.partial("hi \"you\"").json == "{\"text\":\"hi \\\"you\\\"\",\"type\":\"partial\"}", "voice reply")
expect(VoiceReply.error("network").json == "{\"error\":\"network\",\"type\":\"error\"}", "voice error")

func users(_ running: AudioUser...) -> AudioUsers {
    var made = AudioUsers()
    for user in running { expect(made.add(user) == nil, "\(user) may start") }
    return made
}
for user in AudioUser.allCases where user != .lecture {
    var during = users(.lecture)
    expect(during.add(user)?.contains("lecture") == true, "\(user) is refused during a lecture and says why")
    expect(!during.isRunning(user) && !during.remove(user) && during.needSession, "\(user) can't end the lecture's sound")
    var before = users(user)
    expect(before.add(.lecture) != nil, "no lecture starts beside \(user)")
}
var box = users(.artyBox)
expect(!box.needSession, "ArtyBox alone needs no session")
expect(box.add(.artyBoxVoice) == nil && box.needSession, "ArtyBox may listen")
expect(box.remove(.artyBoxVoice) && !box.needSession && box.isRunning(.artyBox), "and rests afterwards")
var onCall = users(.call)
expect(onCall.add(.call) == nil && onCall.add(.dictation) != nil, "a call may set up its sound again, nothing else joins it")
var turns = users(.dictation)
expect(turns.remove(.dictation) && turns.add(.reading) == nil && turns.needSession, "reading follows dictation and keeps the session")

func lecture(_ events: LectureEvent...) -> (state: LectureState, steps: [LectureStep]) {
    var state = LectureState()
    let steps = events.map { state.take($0) }
    return (state, steps)
}
expect(lecture(.started).state.phase == .recording, "recording")
expect(lecture(.started, .interrupted, .interrupted).steps == [.none, .tell, .none], "a pause is told once")
let resumed = lecture(.started, .interrupted, .interruptionOver, .wentOn)
expect(resumed.steps == [.none, .tell, .goOn, .tell] && resumed.state.phase == .recording, "it goes on after a phone call and says so")
let lost = lecture(.started, .interrupted, .interruptionOver, .couldNotGoOn)
expect(lost.steps.last == .keep && lost.state.phase == .idle, "if it can't go on, it is kept and told")
let still = lecture(.started, .interrupted, .cameBack, .couldNotGoOn)
expect(still.steps == [.none, .tell, .goOn, .none] && still.state.phase == .paused, "coming back during the phone call ends nothing")
expect(lecture(.started, .cameBack).steps == [.none, .none], "coming back changes nothing while it records")
expect(lecture(.started, .broke).steps.last == .keep, "a broken recorder is told")
expect(lecture(.started, .checked(isRunning: false), .checked(isRunning: true), .checked(isRunning: false)).steps.last == LectureStep.none, "one silent check is not the end")
expect(lecture(.started, .checked(isRunning: false), .checked(isRunning: false)).steps.last == .keep, "two are")
expect(lecture(.started, .interrupted, .checked(isRunning: false), .checked(isRunning: false)).state.phase == .paused, "a pause is no silence")
expect(lecture(.started, .stopped, .broke, .interrupted, .interruptionOver).steps == [.none, .none, .none, .none, .none], "after Stop nothing is told")

print("\(checks) checks, \(failures) failed")
exit(failures == 0 ? 0 : 1)
