import SwiftUI

struct RootView: View {
    @EnvironmentObject private var server: ServerStore
    @State private var showingSettings = false
    @State private var loadError: String?
    @State private var reloadToken = 0

    var body: some View {
        if let target = server.target {
            ZStack(alignment: .topTrailing) {
                ArtyWebView(target: target, reloadToken: reloadToken, loadError: $loadError)
                    .ignoresSafeArea(edges: .bottom)
                if let loadError {
                    LoadFailureView(message: loadError, retry: { reloadToken += 1 }, changeServer: { showingSettings = true })
                }
                Button {
                    showingSettings = true
                } label: {
                    Image(systemName: "gearshape.fill")
                        .padding(10)
                        .background(.ultraThinMaterial, in: Circle())
                }
                .padding(.trailing, 8)
                .accessibilityLabel("Server settings")
            }
            .sheet(isPresented: $showingSettings) {
                SettingsView(target: target)
            }
            .onChange(of: target.origin) { _ in loadError = nil }
        } else {
            SetupView()
        }
    }
}

private struct LoadFailureView: View {
    let message: String
    let retry: () -> Void
    let changeServer: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            Text(message).multilineTextAlignment(.center)
            Button("Retry", action: retry).buttonStyle(.borderedProminent)
            Button("Change server", action: changeServer)
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(UIColor.systemBackground))
    }
}
