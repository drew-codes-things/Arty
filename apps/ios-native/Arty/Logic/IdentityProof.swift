import CryptoKit
import Foundation

let identityPath = "/v1/identity"
let identityLifetime: TimeInterval = 300
private let identityLabel = "arty-identity:"
private let nonceBytes = 16
private let missingRouteStatus = 404
private let goodStatus = 200
private let firstServerError = 500

func hexText<Bytes: Sequence>(_ bytes: Bytes) -> String where Bytes.Element == UInt8 {
    bytes.map { String(format: "%02x", $0) }.joined()
}

func hmacSHA256(key: [UInt8], _ message: [UInt8]) -> [UInt8] {
    Array(HMAC<SHA256>.authenticationCode(for: message, using: SymmetricKey(data: key)))
}

func newNonce() -> String {
    hexText((0..<nonceBytes).map { _ in UInt8.random(in: 0...255) })
}

func acceptedProofs(key: String, nonce: String) -> Set<String> {
    let stored = hexText(SHA256.hash(data: Data(key.utf8)))
    return Set([key, stored].map { hexText(hmacSHA256(key: Array($0.utf8), Array((identityLabel + nonce).utf8))) })
}

func identityFailure(status: Int, body: Data, key: String, nonce: String) -> ServerFailure? {
    if status == missingRouteStatus {
        return ServerFailure(reason: .tooOld, message: "Arty's server is too old for this app, so the key wasn't sent. Update it on the server.", neverSent: true)
    }
    if status >= firstServerError {
        return ServerFailure(reason: .unreachable, message: "Arty's server isn't answering. The machine running it may be off.", neverSent: true)
    }
    let answer = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any]
    let proofs = Set(answer?["proofs"] as? [String] ?? [])
    if status == goodStatus && !key.isEmpty && !proofs.isDisjoint(with: acceptedProofs(key: key, nonce: nonce)) { return nil }
    return ServerFailure(reason: .notArty, message: "The server at this address can't prove it's your Arty, so the key wasn't sent. On another Wi-Fi, use Arty's https address.", neverSent: true)
}

struct IdentityMemory {
    private var provenAt: Date?

    func isFresh(at now: Date) -> Bool {
        guard let provenAt else { return false }
        let age = now.timeIntervalSince(provenAt)
        return age >= 0 && age < identityLifetime
    }

    mutating func proven(at now: Date) { provenAt = now }

    mutating func forget() { provenAt = nil }
}
