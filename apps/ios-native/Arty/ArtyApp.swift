import SwiftUI

final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        AppParts.shared.notifier.setUp()
        return true
    }
}

@main
struct ArtyApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @Environment(\.scenePhase) private var scenePhase
    private let parts = AppParts.shared

    var body: some Scene {
        WindowGroup {
            RootView(parts: parts, screen: parts.screen, call: parts.call)
                .environmentObject(parts.store)
                .onOpenURL { parts.open($0) }
        }
        .onChange(of: scenePhase) { phase in
            if phase == .background { parts.notifier.appWentAway() }
        }
    }
}
