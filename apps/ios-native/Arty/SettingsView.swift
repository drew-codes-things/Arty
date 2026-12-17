import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var server: ServerStore
    @Environment(\.dismiss) private var dismiss
    let target: ServerTarget
    @State private var typed = ""
    @State private var problem: String?
    @State private var pending: ServerTarget?
    @State private var scanning = false
    @State private var confirmingForget = false

    var body: some View {
        NavigationView {
            Form {
                Section(header: Text("Current server")) {
                    Text(target.origin)
                    if let warning = target.warning { Text(warning).font(.footnote).foregroundColor(.orange) }
                }
                Section(header: Text("Change server")) {
                    TextField("https://your-arty-address", text: $typed)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled(true)
                        .keyboardType(.URL)
                    Button("Use this address") { accept(parseServerAddress(typed)) }
                    Button("Scan QR code") { scanning = true }
                    if let problem { Text(problem).foregroundColor(.red) }
                }
                Section(footer: Text("Forgetting the server also clears the sign-in and data this app stored for it.")) {
                    Button("Forget this server", role: .destructive) { confirmingForget = true }
                }
            }
            .navigationTitle("Settings")
            .toolbar { Button("Done") { dismiss() } }
        }
        .navigationViewStyle(.stack)
        .sheet(isPresented: $scanning) {
            QRScannerView(onCode: { code in scanning = false; accept(targetFromScannedCode(code)) }, onCancel: { scanning = false })
        }
        .alert("Unencrypted address", isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } })) {
            Button("Use it anyway") {
                if let pending { server.save(pending) }
                pending = nil
                dismiss()
            }
            Button("Cancel", role: .cancel) { pending = nil }
        } message: {
            Text(pending?.warning ?? "")
        }
        .alert("Forget this server?", isPresented: $confirmingForget) {
            Button("Forget", role: .destructive) {
                server.forget()
                dismiss()
            }
            Button("Cancel", role: .cancel) {}
        }
    }

    private func accept(_ result: Result<ServerTarget, AddressError>) {
        switch result {
        case .failure(let error):
            problem = error.message
        case .success(let chosen):
            problem = nil
            if chosen.warning == nil {
                server.save(chosen)
                dismiss()
            } else {
                pending = chosen
            }
        }
    }
}
