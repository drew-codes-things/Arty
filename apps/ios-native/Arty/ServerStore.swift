import Foundation
import WebKit

final class ServerStore: ObservableObject {
    private static let lastOriginKey = "lastServerOrigin"
    private static let addressChangedKey = "addressChanged"
    private let keychain = KeychainStore()
    private let defaults: UserDefaults

    @Published private(set) var client: ServerClient?
    var onChange: () -> Void = {}

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        client = keychain.load().map { ServerClient(connection: $0) }
    }

    func save(_ connection: Connection) throws {
        try keychain.save(connection)
        let known = defaults.string(forKey: Self.lastOriginKey)
        if known != nil && known != connection.origin { addressChanged = true }
        defaults.set(connection.origin, forKey: Self.lastOriginKey)
        client?.close()
        if addressChanged { onChange() }
        client = ServerClient(connection: connection)
    }

    private(set) var addressChanged: Bool {
        get { defaults.bool(forKey: Self.addressChangedKey) }
        set { defaults.set(newValue, forKey: Self.addressChangedKey) }
    }

    func addressChangeWasTold() {
        addressChanged = false
    }

    func forgetKeys() {
        keychain.forget()
        client?.close()
        onChange()
        client = nil
    }

    func forgetEverything() {
        forgetKeys()
        defaults.removeObject(forKey: Self.lastOriginKey)
        WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) {}
    }
}
