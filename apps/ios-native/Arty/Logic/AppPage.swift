import Foundation

let appScheme = "arty-app"
let appHost = "app"
let appStartPath = "index.html"
let appPageAddress = "\(appScheme)://\(appHost)/\(appStartPath)"
let sharedFilePrefix = "/shared/"

private let bundledRootFiles: Set<String> = [appStartPath, "app.css"]
private let bundledFolders: Set<String> = ["js", "fonts", "icons"]
private let plainFileCharacters = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
private let webKitErrorDomain = "WebKitErrorDomain"
private let frameLoadInterrupted = 102
private let outsideSchemes: Set<String> = ["http", "https", "mailto", "tel", "sms"]

let appPagePolicy = [
    "default-src 'none'", "script-src 'self' \(appScheme):", "style-src 'self' \(appScheme):", "font-src 'self' \(appScheme):",
    "connect-src 'self' \(appScheme):", "img-src 'self' \(appScheme): blob: data:", "media-src 'self' \(appScheme): blob:",
    "object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-src 'none'", "frame-ancestors 'none'",
].joined(separator: "; ")

let blockWebContentRules = """
[
  {"trigger": {"url-filter": "^https?://"}, "action": {"type": "block"}},
  {"trigger": {"url-filter": "^wss?://"}, "action": {"type": "block"}},
  {"trigger": {"url-filter": "^ftp://"}, "action": {"type": "block"}}
]
"""

private func isPlainFileName(_ name: Substring) -> Bool {
    !name.isEmpty && !name.hasPrefix(".") && name.unicodeScalars.allSatisfy(plainFileCharacters.contains)
}

func bundledFile(for path: String) -> String? {
    let wanted = path == "/" ? appStartPath : String(path.dropFirst())
    guard path.hasPrefix("/") else { return nil }
    if bundledRootFiles.contains(wanted) { return wanted }
    let parts = wanted.split(separator: "/", omittingEmptySubsequences: false)
    guard parts.count > 1, bundledFolders.contains(String(parts[0])), parts.allSatisfy(isPlainFileName) else { return nil }
    return wanted
}

func mayWatchThroughCamera(scheme: String, isMainFrame: Bool, isCameraOnly: Bool) -> Bool {
    scheme == appScheme && isMainFrame && isCameraOnly
}

func contentType(ofFile name: String) -> String {
    switch (name as NSString).pathExtension.lowercased() {
    case "html": return "text/html; charset=utf-8"
    case "js": return "text/javascript; charset=utf-8"
    case "css": return "text/css; charset=utf-8"
    case "json": return "application/json"
    case "ttf": return "font/ttf"
    case "png": return "image/png"
    case "svg": return "image/svg+xml"
    default: return "application/octet-stream"
    }
}

func pageHeaders(contentType: String, length: Int) -> [String: String] {
    [
        "Content-Type": contentType, "Content-Length": String(length), "Content-Security-Policy": appPagePolicy,
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    ]
}

func sharedFileId(inPath path: String) -> String? {
    guard path.hasPrefix(sharedFilePrefix) else { return nil }
    let id = String(path.dropFirst(sharedFilePrefix.count))
    return UUID(uuidString: id) == nil ? nil : id
}

func mayUseBridge(scheme: String, host: String, isMainFrame: Bool) -> Bool {
    isMainFrame && scheme == appScheme && host == appHost
}

enum LinkDecision: Equatable {
    case loadInApp
    case openOutside
    case refuse
}

func decideLink(_ url: URL, isMainFrame: Bool) -> LinkDecision {
    guard isMainFrame, let scheme = url.scheme?.lowercased() else { return .refuse }
    if scheme == appScheme { return url.host == appHost && bundledFile(for: url.path) == appStartPath ? .loadInApp : .refuse }
    return outsideSchemes.contains(scheme) ? .openOutside : .refuse
}

func isCancelledLoad(domain: String, code: Int) -> Bool {
    (domain == NSURLErrorDomain && code == NSURLErrorCancelled) || (domain == webKitErrorDomain && code == frameLoadInterrupted)
}
