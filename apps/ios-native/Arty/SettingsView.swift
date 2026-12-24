import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var server: ServerStore
    @Environment(\.dismiss) private var dismiss
    @State private var isForgetting = false

    var body: some View {
        NavigationView {
            Form {
                Section(header: Text("Server")) {
                    Text(server.client?.connection.origin ?? "Not linked")
                    if server.client?.connection.origin.hasPrefix("http://") == true { Text(lanHttpWarning).font(.footnote).foregroundColor(.orange) }
                    NavigationLink("Link again or change the server") {
                        SetupForm(onSaved: { dismiss() }).navigationTitle("Link with Arty")
                    }
                }
                Section(footer: Text("The key goes from this iPhone's Keychain. Your chats stay until you choose Forget everything under More.")) {
                    Button("Forget the key", role: .destructive) { isForgetting = true }
                }
            }
            .navigationTitle("Settings")
            .toolbar { Button("Done") { dismiss() } }
        }
        .navigationViewStyle(.stack)
        .alert("Forget the key?", isPresented: $isForgetting) {
            Button("Forget", role: .destructive) {
                dismiss()
                AppParts.shared.forget(everything: false)
            }
            Button("Cancel", role: .cancel) {}
        }
    }
}
