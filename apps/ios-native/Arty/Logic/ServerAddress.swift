import Foundation

let iosPagePath = "/ios/"
let setupCodeFirstVersion = 1
let setupCodeLastVersion = 2

enum AddressError: Error, Equatable {
    case empty
    case notWebAddress
    case hasUsername
    case missingHost
    case plainHttpOverInternet
    case notASetupCode
    case newerSetupCode
    case setupCodeWithoutAddress
}

extension AddressError {
    var message: String {
        switch self {
        case .empty: return "Enter the address of your Arty server."
        case .notWebAddress: return "The address must start with https:// or http://."
        case .hasUsername: return "The address has a username in it, which can hide where it really goes, so it was refused."
        case .missingHost: return "The address has no server name in it."
        case .plainHttpOverInternet: return "Plain http is only allowed for a server on your own network. Use an https address."
        case .notASetupCode: return "That isn't an Arty setup code. On the computer, open Arty's tray menu and choose Phone setup code."
        case .newerSetupCode: return "This setup code is from a newer Arty. Update this app, then scan it again."
        case .setupCodeWithoutAddress: return "The setup code has no address in it. Type the address instead."
        }
    }
}

struct ServerTarget: Equatable {
    let origin: String
    let pageURL: URL
    let warning: String?
}

let lanHttpWarning = "This address is not encrypted (http). Anyone on your network could read what you send. Use it only on a network you trust."

func normalizedHost(_ host: String) -> String {
    var name = host.lowercased()
    if name.hasPrefix("[") && name.hasSuffix("]") { name = String(name.dropFirst().dropLast()) }
    return name
}

func isCanonicalIPv4Part(_ part: Substring) -> Bool {
    guard !part.isEmpty, part.allSatisfy({ $0.isASCII && $0.isNumber }) else { return false }
    if part.count > 1 && part.hasPrefix("0") { return false }
    guard let value = Int(part) else { return false }
    return (0...255).contains(value)
}

func isLocalNetworkHost(_ host: String) -> Bool {
    let name = normalizedHost(host)
    if name == "localhost" || name.hasSuffix(".local") { return true }
    if !name.contains(".") && !name.contains(":") { return true }
    if name.contains(":") { return name == "::1" || name.hasPrefix("fe80:") || name.hasPrefix("fc") || name.hasPrefix("fd") }
    let pieces = name.split(separator: ".", omittingEmptySubsequences: false)
    guard pieces.count == 4, pieces.allSatisfy(isCanonicalIPv4Part) else { return false }
    let parts = pieces.compactMap { Int($0) }
    switch (parts[0], parts[1]) {
    case (10, _), (127, _), (192, 168), (169, 254): return true
    case (172, 16...31): return true
    default: return false
    }
}

func parseServerAddress(_ typed: String) -> Result<ServerTarget, AddressError> {
    let trimmed = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    if trimmed.isEmpty { return .failure(.empty) }
    let withScheme = trimmed.contains("://") ? trimmed : "https://" + trimmed
    guard var parts = URLComponents(string: withScheme), let scheme = parts.scheme?.lowercased() else {
        return .failure(.notWebAddress)
    }
    guard scheme == "https" || scheme == "http" else { return .failure(.notWebAddress) }
    if parts.user != nil || parts.password != nil { return .failure(.hasUsername) }
    guard let host = parts.host, !host.isEmpty else { return .failure(.missingHost) }
    let isPlainHttp = scheme == "http"
    if isPlainHttp && !isLocalNetworkHost(host) { return .failure(.plainHttpOverInternet) }
    parts.scheme = scheme
    parts.path = ""
    parts.query = nil
    parts.fragment = nil
    guard let origin = parts.string, let page = URL(string: origin + iosPagePath) else {
        return .failure(.notWebAddress)
    }
    return .success(ServerTarget(origin: origin, pageURL: page, warning: isPlainHttp ? lanHttpWarning : nil))
}

func addressFromScannedCode(_ scanned: String) -> Result<String, AddressError> {
    let trimmed = scanned.trimmingCharacters(in: .whitespacesAndNewlines)
    guard trimmed.hasPrefix("{") else { return .success(trimmed) }
    guard let data = trimmed.data(using: .utf8),
          let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let version = object["arty"] as? Int, version >= setupCodeFirstVersion else {
        return .failure(.notASetupCode)
    }
    if version > setupCodeLastVersion { return .failure(.newerSetupCode) }
    guard let address = (object["url"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines), !address.isEmpty else {
        return .failure(.setupCodeWithoutAddress)
    }
    return .success(address)
}

func targetFromScannedCode(_ scanned: String) -> Result<ServerTarget, AddressError> {
    switch addressFromScannedCode(scanned) {
    case .success(let address): return parseServerAddress(address)
    case .failure(let error): return .failure(error)
    }
}

func defaultPort(for scheme: String) -> Int {
    scheme == "https" ? 443 : 80
}

func isSameOrigin(scheme: String?, host: String?, port: Int?, origin: String) -> Bool {
    guard let scheme = scheme?.lowercased(), let host = host.map(normalizedHost),
          let known = URLComponents(string: origin), let knownScheme = known.scheme?.lowercased(),
          let knownHost = known.host.map(normalizedHost) else { return false }
    return scheme == knownScheme
        && host == knownHost
        && (port ?? defaultPort(for: scheme)) == (known.port ?? defaultPort(for: knownScheme))
}

func isSameOrigin(_ url: URL, as origin: String) -> Bool {
    isSameOrigin(scheme: url.scheme, host: url.host, port: url.port, origin: origin)
}

enum LinkDecision: Equatable {
    case loadInApp
    case openInSafari
    case refuse
}

func decideLink(_ url: URL, origin: String) -> LinkDecision {
    guard let scheme = url.scheme?.lowercased() else { return .refuse }
    if scheme == "about" || scheme == "blob" { return .loadInApp }
    if scheme == "http" || scheme == "https" {
        return isSameOrigin(url, as: origin) ? .loadInApp : .openInSafari
    }
    if scheme == "mailto" || scheme == "tel" { return .openInSafari }
    return .refuse
}
