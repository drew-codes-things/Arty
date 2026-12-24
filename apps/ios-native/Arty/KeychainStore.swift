import Foundation
import Security

struct Connection: Codable, Equatable {
    let origin: String
    let credentials: Credentials
}

struct KeychainError: LocalizedError {
    let status: OSStatus
    var errorDescription: String? { "The iPhone's Keychain refused the key (\(status))." }
}

struct KeychainStore {
    private static let item: [CFString: Any] = [
        kSecClass: kSecClassGenericPassword, kSecAttrService: "arty.connection", kSecAttrAccount: "server",
    ]

    func load() -> Connection? {
        var query = Self.item
        query[kSecReturnData] = true
        var found: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess, let data = found as? Data else { return nil }
        return try? JSONDecoder().decode(Connection.self, from: data)
    }

    func save(_ connection: Connection) throws {
        let data = try JSONEncoder().encode(connection)
        forget()
        var item = Self.item
        item[kSecValueData] = data
        item[kSecAttrAccessible] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(item as CFDictionary, nil)
        if status != errSecSuccess { throw KeychainError(status: status) }
    }

    func forget() {
        SecItemDelete(Self.item as CFDictionary)
    }
}
