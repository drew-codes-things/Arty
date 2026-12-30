import SwiftUI

struct RootView: View {
    let parts: AppParts
    @EnvironmentObject private var server: ServerStore
    @ObservedObject var screen: Screen
    @ObservedObject var call: CallController
    @State private var loadError: String?

    private var isPageCovered: Bool {
        call.isActive || screen.isArtyBoxOpen || screen.sheet != nil
    }

    var body: some View {
        Group {
            if let client = server.client {
                ZStack {
                    ArtyWebView(parts: parts, client: client, isCovered: isPageCovered, loadError: $loadError)
                        .ignoresSafeArea(edges: .bottom)
                        .id(ObjectIdentifier(client))
                    if let loadError { Text("Arty's page can't be shown. \(loadError)").padding(24) }
                }
                .fullScreenCover(isPresented: $screen.isArtyBoxOpen) {
                    ArtyBoxView(client: client, close: { screen.isArtyBoxOpen = false })
                }
            } else {
                SetupView()
            }
        }
        .sheet(item: $screen.sheet) { sheet in
            switch sheet {
            case .settings: SettingsView().environmentObject(server)
            case .share(let file): ShareSheet(file: file)
            }
        }
        .overlay {
            if call.isActive { CallView(call: call).frame(maxWidth: .infinity, maxHeight: .infinity).background(Color(UIColor.systemBackground)) }
        }
    }
}

private struct ShareSheet: UIViewControllerRepresentable {
    let file: URL

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let sheet = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        sheet.completionWithItemsHandler = { _, _, _, _ in try? FileManager.default.removeItem(at: file.deletingLastPathComponent()) }
        return sheet
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
