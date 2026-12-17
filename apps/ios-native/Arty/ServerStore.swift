import Foundation
import WebKit

final class ServerStore: ObservableObject {
    private static let addressKey = "serverOrigin"
    private let defaults: UserDefaults
    private var forgetting = false

    @Published private(set) var target: ServerTarget?

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        if let saved = defaults.string(forKey: Self.addressKey), case .success(let known) = parseServerAddress(saved) {
            target = known
        }
    }

    func save(_ chosen: ServerTarget) {
        defaults.set(chosen.origin, forKey: Self.addressKey)
        target = chosen
    }

    func forget() {
        guard !forgetting else { return }
        forgetting = true
        WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) {
            DispatchQueue.main.async {
                self.defaults.removeObject(forKey: Self.addressKey)
                self.target = nil
                self.forgetting = false
            }
        }
    }
}
