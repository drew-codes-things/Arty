import Foundation

struct Credentials: Codable, Equatable {
    let key: String
    let accessId: String
    let accessSecret: String

    var hasAccess: Bool { !accessId.isEmpty && !accessSecret.isEmpty }
}

struct LinkOffer: Equatable {
    let offer: String
    let code: String
    let homeAddress: String
}

enum SetupCode: Equatable {
    case address(ServerTarget)
    case keys(ServerTarget, Credentials)
    case link(ServerTarget, LinkOffer)
}

struct SetupProblem: Error, Equatable {
    let message: String
}

private let linkCodeVersion = 2
private let codeLength = 32
private let offerLengths = 8...64
private let lowerHex = Set("0123456789abcdef")
private let offerCharacters = Set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")

private func isVisibleAscii(_ text: String) -> Bool {
    text.unicodeScalars.allSatisfy { $0.value > 0x20 && $0.value < 0x7F }
}

func checkedCredentials(key: String, accessId: String, accessSecret: String) -> Result<Credentials, SetupProblem> {
    let parts = [key, accessId, accessSecret].map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
    if parts[0].isEmpty { return .failure(SetupProblem(message: "The app key is missing.")) }
    if parts[1].isEmpty != parts[2].isEmpty { return .failure(SetupProblem(message: "The access id and the access secret go together: fill in both or neither.")) }
    guard parts.allSatisfy(isVisibleAscii) else { return .failure(SetupProblem(message: "The keys have a character in them that can't be right.")) }
    return .success(Credentials(key: parts[0], accessId: parts[1], accessSecret: parts[2]))
}

func readSetupCode(_ scanned: String) -> Result<SetupCode, SetupProblem> {
    let target: ServerTarget
    switch targetFromScannedCode(scanned) {
    case .failure(let error): return .failure(SetupProblem(message: error.message))
    case .success(let found): target = found
    }
    guard let object = (try? JSONSerialization.jsonObject(with: Data(scanned.utf8))) as? [String: Any] else { return .success(.address(target)) }
    let field = { (name: String) in (object[name] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
    if object["arty"] as? Int == linkCodeVersion {
        let offer = LinkOffer(offer: field("offer"), code: field("code"), homeAddress: field("home"))
        let isWhole = offerLengths.contains(offer.offer.count) && offer.offer.allSatisfy(offerCharacters.contains)
            && offer.code.count == codeLength && offer.code.allSatisfy(lowerHex.contains)
        return isWhole ? .success(.link(target, offer)) : .failure(SetupProblem(message: "This link code is damaged. Show a new one in Arty Desktop."))
    }
    return checkedCredentials(key: field("key"), accessId: field("id"), accessSecret: field("secret")).map { .keys(target, $0) }
}
