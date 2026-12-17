import SwiftUI

@main
struct ArtyApp: App {
    @StateObject private var server = ServerStore()

    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(server)
        }
    }
}
