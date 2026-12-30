import Foundation

let artyBoxScheme = "arty-box"
let artyBoxAddress = "\(artyBoxScheme)://\(appHost)/artybox/?native=1"
private let artyBoxFolder = "/artybox/"
private let keyedPaths: Set<String> = ["/v1/chat/completions", "/v1/artybox/character", "/v1/artybox/characters"]
private let characterPattern = "^/v1/artybox/characters/[0-9a-f]{16}$"
private let keyedPostPattern = "^/v1/(speech|chat/turns/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/stop)$"
private let keyedGetPaths: Set<String> = ["/v1/artybox/jobs", "/v1/artybox/addons"]
private let addonPattern = "^/v1/artybox/addons/[0-9a-f]{16}$"
private let ownPageHeader = "x-artybox-own-page"
private let ownPageMark = "1"
private let badGateway = 502

let artyBoxPolicy = [
    "default-src 'self' \(artyBoxScheme):", "script-src 'self' \(artyBoxScheme):", "style-src 'self' \(artyBoxScheme):",
    "font-src 'self' \(artyBoxScheme):", "connect-src 'self' \(artyBoxScheme): blob:", "img-src 'self' \(artyBoxScheme): blob: data:",
    "media-src 'self' \(artyBoxScheme): blob:", "worker-src 'self' \(artyBoxScheme): blob:", "object-src 'none'", "base-uri 'none'",
    "form-action 'none'", "frame-ancestors 'none'",
].joined(separator: "; ")

let artyBoxVoiceScript = """
(() => {
  delete window.SpeechRecognition;
  delete window.webkitSpeechRecognition;
  const bridge = new EventTarget();
  bridge.onmessage = null;
  bridge.postMessage = (text) => window.webkit.messageHandlers.artyBoxVoice.postMessage(String(text));
  bridge.hear = (data) => {
    const event = new MessageEvent("message", { data });
    bridge.onmessage?.(event);
    bridge.dispatchEvent(event);
  };
  window.ArtyBoxVoice = bridge;
})();
"""

enum ArtyBoxAccess: Equatable {
    case file
    case keyed
    case refuse

    var keyUse: KeyUse { self == .keyed ? .withKey : .provenServer }
}

private func matches(_ text: String, _ pattern: String) -> Bool {
    text.range(of: pattern, options: .regularExpression) != nil
}

func artyBoxAccess(method: String, path: String, hasQuery: Bool) -> ArtyBoxAccess {
    guard isPlainPath(path) else { return .refuse }
    if path.hasPrefix(artyBoxFolder) { return method == "GET" ? .file : .refuse }
    if keyedPaths.contains(path) || matches(path, characterPattern) { return .keyed }
    if hasQuery { return .refuse }
    if method == "GET" && (keyedGetPaths.contains(path) || matches(path, addonPattern)) { return .keyed }
    return method == "POST" && matches(path, keyedPostPattern) ? .keyed : .refuse
}

func artyBoxHeaders(_ headers: [String: String]) -> [String: String] {
    let mark = headers.filter { name, value in name.lowercased() == ownPageHeader && value == ownPageMark }
    return passableHeaders(headers).merging(mark) { kept, _ in kept }
}

func passableStatus(_ status: Int) -> Int {
    (100...599).contains(status) && !isRedirect(status) ? status : badGateway
}

func isArtyBoxPage(_ url: URL) -> Bool {
    url.scheme == artyBoxScheme && url.host == appHost && url.path.hasPrefix("/artybox")
}

enum VoiceReply {
    case partial(String)
    case final(String)
    case error(String)

    var json: String {
        let fields: [String: String]
        switch self {
        case .partial(let text): fields = ["type": "partial", "text": text]
        case .final(let text): fields = ["type": "final", "text": text]
        case .error(let reason): fields = ["type": "error", "error": reason]
        }
        guard let data = try? JSONSerialization.data(withJSONObject: fields, options: .sortedKeys) else { return "{}" }
        return String(decoding: data, as: UTF8.self)
    }
}
