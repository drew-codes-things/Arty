import CryptoKit
import Foundation

struct PhoneLinkError: Error, Equatable {
    let message: String

    static let changedOnTheWay = PhoneLinkError(message: "Arty's answer to the link was changed on the way, so nothing was saved. Show a new code and scan again.")
    static let notThisArty = PhoneLinkError(message: "That answer didn't come from the Arty that showed the code, so nothing was saved. Show a new code and scan again.")
    static let wrongShape = PhoneLinkError(message: "Arty's answer to the link wasn't the right shape.")
}

enum LinkRole: String {
    case phone = "app"
    case phoneSealing = "app-sealed-1"
    case arty
}

enum LinkMath {
    static let context = "arty-phone-link-v1"
    static let sealVersion = 1
    static let elementBytes = 256
    private static let limbCount = 64
    private static let hashBlocks = 5
    private static let secretBytes = 288
    private static let sealNonceBytes = 16
    private static let sealTagBytes = 32
    private static let sealBlockBytes = 32
    private static let keyPrefix = "arty_dev_"
    private static let primeText =
        "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD"
        + "EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
        + "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F"
        + "83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
        + "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510"
        + "15728E5A8AACAA68FFFFFFFFFFFFFFFF"

    static let one = small(1)
    static let generator = small(2)
    static let group = OddModulus(limbs(fromBigEndian: bytes(fromHex: primeText) ?? [], count: limbCount))
    static let order = halved(subtracted(group.limit, one))
    static let phoneBlind = hashedElement("M")
    static let artyBlind = hashedElement("N")

    private static func small(_ value: UInt32) -> Limbs {
        var made = Limbs(repeating: 0, count: limbCount)
        made[0] = value
        return made
    }

    private static func halved(_ value: Limbs) -> Limbs {
        value.indices.map { place in
            let above = place + 1 < value.count ? value[place + 1] : 0
            return (value[place] >> 1) | (above << 31)
        }
    }

    static func bytes(fromHex text: String) -> [UInt8]? {
        let digits = Array(text.utf8)
        guard digits.count % 2 == 0 else { return nil }
        var made: [UInt8] = []
        for start in stride(from: 0, to: digits.count, by: 2) {
            guard let high = nibble(digits[start]), let low = nibble(digits[start + 1]) else { return nil }
            made.append(high << 4 | low)
        }
        return made
    }

    private static func nibble(_ digit: UInt8) -> UInt8? {
        switch digit {
        case 48...57: return digit - 48
        case 65...70: return digit - 55
        case 97...102: return digit - 87
        default: return nil
        }
    }

    private static func hashedElement(_ label: String) -> Limbs {
        let blocks = (0..<hashBlocks).flatMap { index in
            Array(SHA512.hash(data: Data("\(context)|\(label)".utf8) + Data([UInt8(index)])))
        }
        return group.power(reduced(blocks, modulo: group.limit), generator)
    }

    static func codeScalar(_ code: String) -> Limbs {
        reduced(Array(SHA512.hash(data: Data("\(context)|code|\(code)".utf8))), modulo: order)
    }

    static func newSecret() -> Limbs {
        secret(fromRandom: (0..<secretBytes).map { _ in UInt8.random(in: 0...255) })
    }

    static func secret(fromRandom random: [UInt8]) -> Limbs {
        var made = reduced(random, modulo: subtracted(order, one))
        for place in made.indices {
            made[place] = made[place] &+ 1
            if made[place] != 0 { break }
        }
        return made
    }

    static func share(secret: Limbs, code: String) -> String {
        let blinded = group.power(phoneBlind, codeScalar(code))
        return hexText(bigEndianBytes(group.product(group.power(generator, secret), blinded)))
    }

    static func element(_ share: String) throws -> Limbs {
        let isLowerCase = share == share.lowercased()
        guard isLowerCase, share.utf8.count == elementBytes * 2, let raw = bytes(fromHex: share) else { throw PhoneLinkError.wrongShape }
        let value = limbs(fromBigEndian: raw, count: limbCount)
        let highest = subtracted(group.limit, one)
        let isInRange = !isAtLeast(one, value) && !isAtLeast(value, highest)
        guard isInRange, group.power(value, order) == one else { throw PhoneLinkError.wrongShape }
        return value
    }

    static func sharedKey(secret: Limbs, code: String, phoneShare: String, artyShare: String) throws -> [UInt8] {
        let theirs = try element(artyShare)
        let scalar = codeScalar(code)
        let unblinded = group.product(theirs, group.power(artyBlind, subtracted(order, scalar)))
        let shared = group.power(unblinded, secret)
        let shares = (bytes(fromHex: phoneShare) ?? []) + (bytes(fromHex: artyShare) ?? [])
        var transcript = Data(context.utf8)
        for part in [shares, bigEndianBytes(shared), bigEndianBytes(scalar)] { transcript.append(contentsOf: part) }
        return Array(SHA256.hash(data: transcript))
    }

    private static func keyed(_ key: [UInt8], _ label: String) -> [UInt8] {
        hmacSHA256(key: key, Array("\(context)|\(label)".utf8))
    }

    static func proof(_ key: [UInt8], _ role: LinkRole) -> String {
        hexText(keyed(key, "proof|\(role.rawValue)"))
    }

    static func deviceKey(_ key: [UInt8]) -> String {
        let text = Data(keyed(key, "token")).base64EncodedString()
        return keyPrefix + text.replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }

    static func openSealed(_ key: [UInt8], _ sealed: String) throws -> [UInt8] {
        guard let raw = bytes(fromHex: sealed), raw.count >= sealNonceBytes + sealTagBytes else { throw PhoneLinkError.changedOnTheWay }
        let nonce = Array(raw.prefix(sealNonceBytes))
        let hidden = Array(raw.dropFirst(sealNonceBytes).dropLast(sealTagBytes))
        let expected = hmacSHA256(key: keyed(key, "seal-tag"), nonce + hidden)
        guard isSameText(hexText(raw.suffix(sealTagBytes)), hexText(expected)) else { throw PhoneLinkError.changedOnTheWay }
        let streamKey = keyed(key, "seal-stream")
        var opened: [UInt8] = []
        var block: [UInt8] = []
        for (offset, byte) in hidden.enumerated() {
            let place = offset % sealBlockBytes
            if place == 0 { block = hmacSHA256(key: streamKey, nonce + bigEndianBytes([UInt32(offset / sealBlockBytes)])) }
            opened.append(byte ^ block[place])
        }
        return opened
    }

    static func isSameText(_ left: String, _ right: String) -> Bool {
        let (first, second) = (Array(left.utf8), Array(right.utf8))
        return first.count == second.count && zip(first, second).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }
}

struct PhoneLink {
    static let beginPath = "/link/phone/begin"
    static let finishPath = "/link/phone/finish"

    let offer: LinkOffer
    let secret: Limbs
    let share: String

    init(offer: LinkOffer, secret: Limbs = LinkMath.newSecret()) {
        self.offer = offer
        self.secret = secret
        share = LinkMath.share(secret: secret, code: offer.code)
    }

    func beginBody(name: String) -> [String: Any] {
        ["offer": offer.offer, "name": name, "share": share]
    }

    func agreedKey(begun: [String: Any]) throws -> [UInt8] {
        let key = try LinkMath.sharedKey(secret: secret, code: offer.code, phoneShare: share, artyShare: begun["share"] as? String ?? "")
        guard LinkMath.isSameText(begun["proof"] as? String ?? "", LinkMath.proof(key, .arty)) else { throw PhoneLinkError.notThisArty }
        return key
    }

    func finishBody(begun: [String: Any], key: [UInt8]) -> [String: Any] {
        ["offer": offer.offer, "session": begun["session"] as? String ?? "", "proof": LinkMath.proof(key, .phoneSealing), "seal": LinkMath.sealVersion]
    }

    func credentials(finished: [String: Any], key: [UInt8]) throws -> Credentials {
        let isOpenAccess = finished["access"].map { !($0 is NSNull) } ?? false
        guard let sealed = finished["sealed_access"] as? String else {
            if isOpenAccess || finished["sealed_access"] != nil { throw PhoneLinkError.changedOnTheWay }
            return Credentials(key: LinkMath.deviceKey(key), accessId: "", accessSecret: "")
        }
        let opened = Data(try LinkMath.openSealed(key, sealed))
        guard let access = (try? JSONSerialization.jsonObject(with: opened)) as? [String: Any] else { throw PhoneLinkError.changedOnTheWay }
        let checked = checkedCredentials(key: LinkMath.deviceKey(key), accessId: access["id"] as? String ?? "", accessSecret: access["secret"] as? String ?? "")
        guard case .success(let credentials) = checked else { throw PhoneLinkError.changedOnTheWay }
        return credentials
    }
}
