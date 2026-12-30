import Foundation

private let allowedMethods: Set<String> = ["GET", "POST", "PUT", "PATCH", "DELETE"]
private let allowedPrefixes = ["/v1/", "/arty-files/"]
private let passedHeaders: Set<String> = ["accept", "content-type", "x-filename", "x-arty-chat-id", "x-arty-pc-session"]
private let answeredHeaders: Set<String> = ["content-type", "content-disposition", "retry-after", "x-arty-pc-picture"]
private let accessHostSuffix = ".cloudflareaccess.com"
private let requestIdPattern = "^r[0-9a-f]{16}-[0-9]{1,12}$"
private let typedKeyPattern = "^[!-~]{1,512}\\z"
private let accessPath = "/cdn-cgi/access/"
private let firstRedirect = 300
private let firstClientError = 400

enum FailureReason: String {
    case ok
    case unreachable
    case tooOld
    case notArty
    case refused
    case accessLapsed
}

struct ServerFailure: Error, Equatable {
    let reason: FailureReason
    let message: String
    let neverSent: Bool
}

enum KeyUse: Equatable {
    case withKey
    case provenServer
    case open
}

func credentialHeaders(_ credentials: Credentials, for use: KeyUse, isPlainHttp: Bool) -> [String: String] {
    var headers: [String: String] = [:]
    if use == .withKey { headers["Authorization"] = "Bearer \(credentials.key)" }
    if credentials.hasAccess && (use == .withKey || !isPlainHttp) {
        headers["CF-Access-Client-Id"] = credentials.accessId
        headers["CF-Access-Client-Secret"] = credentials.accessSecret
    }
    return headers
}

func credentialsToSend(_ own: Credentials, typedKey: String?) -> Credentials {
    guard let typedKey else { return own }
    return Credentials(key: typedKey, accessId: own.accessId, accessSecret: own.accessSecret)
}

func isRequestId(_ text: String) -> Bool {
    text.range(of: requestIdPattern, options: .regularExpression) != nil
}

struct PageRequest: Equatable {
    let id: String
    let method: String
    let path: String
    let headers: [String: String]
    let text: String?
    let hasBody: Bool
    let typedKey: String?

    init?(_ message: [String: Any]) {
        guard let id = message["id"] as? String, isRequestId(id),
              let method = message["method"] as? String, allowedMethods.contains(method),
              let path = message["path"] as? String, isServerPath(path) else { return nil }
        let typedKey = message["typedKey"] as? String
        if let typedKey, typedKey.range(of: typedKeyPattern, options: .regularExpression) == nil { return nil }
        self.id = id
        self.method = method
        self.path = path
        headers = passableHeaders(message["headers"] as? [String: String] ?? [:])
        text = message["text"] as? String
        hasBody = message["hasBody"] as? Bool ?? false
        self.typedKey = typedKey
    }
}

func passableHeaders(_ headers: [String: String]) -> [String: String] {
    headers.filter { name, value in
        passedHeaders.contains(name.lowercased()) && value.unicodeScalars.allSatisfy { $0.value >= 0x20 && $0.value < 0x7F }
    }
}

func headersForPage(_ headers: [AnyHashable: Any]) -> [String: String] {
    var passed: [String: String] = [:]
    for (name, value) in headers {
        guard let name = name as? String, let value = value as? String, answeredHeaders.contains(name.lowercased()) else { continue }
        passed[name] = value
    }
    return passed
}

private func isPlainSegment(_ segment: Substring) -> Bool {
    guard let name = String(segment).removingPercentEncoding else { return false }
    return name != "." && name != ".." && !name.contains("/") && !name.contains("\\")
}

func isPlainPath(_ path: String) -> Bool {
    let isVisibleAscii = path.unicodeScalars.allSatisfy { $0.value > 0x20 && $0.value < 0x7F }
    guard path.hasPrefix("/"), isVisibleAscii, !path.contains("#"), !path.contains("\\") else { return false }
    let beforeQuery = path.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)[0]
    return !beforeQuery.contains("//") && beforeQuery.split(separator: "/").allSatisfy(isPlainSegment)
}

func isServerPath(_ path: String) -> Bool {
    isPlainPath(path) && allowedPrefixes.contains { path.hasPrefix($0) }
}

func serverURL(origin: String, path: String) -> URL? {
    guard isPlainPath(path), let url = URL(string: origin + path), isSameOrigin(url, as: origin) else { return nil }
    return url
}

func isRedirect(_ status: Int) -> Bool {
    (firstRedirect..<firstClientError).contains(status)
}

func redirectFailure(location: String?) -> ServerFailure {
    let target = location.flatMap { URLComponents(string: $0) }
    let isAccessPage = target?.host?.lowercased().hasSuffix(accessHostSuffix) == true || target?.path.contains(accessPath) == true
    if isAccessPage {
        return ServerFailure(reason: .accessLapsed, message: "The access page in front of Arty refused this iPhone. Link it again in Settings.", neverSent: false)
    }
    return ServerFailure(reason: .notArty, message: "Arty's address sent the app somewhere else. Use its full https address in Settings.", neverSent: false)
}

func wasNeverSent(_ code: URLError.Code) -> Bool {
    switch code {
    case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed, .notConnectedToInternet, .dataNotAllowed, .internationalRoamingOff,
         .callIsActive, .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateNotYetValid,
         .serverCertificateHasUnknownRoot, .appTransportSecurityRequiresSecureConnection, .badURL, .unsupportedURL:
        return true
    default:
        return false
    }
}

func connectionFailure(_ error: Error) -> ServerFailure {
    if let known = error as? ServerFailure { return known }
    let neverSent = (error as? URLError).map { wasNeverSent($0.code) } ?? false
    return ServerFailure(reason: .unreachable, message: error.localizedDescription, neverSent: neverSent)
}
