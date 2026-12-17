import SwiftUI

struct SetupView: View {
    @EnvironmentObject private var server: ServerStore
    @State private var typed = ""
    @State private var problem: String?
    @State private var pending: ServerTarget?
    @State private var scanning = false

    var body: some View {
        NavigationView {
            Form {
                Section(header: Text("Your Arty server"), footer: Text("Type its address, or scan the setup code QR from Arty on your computer.")) {
                    TextField("https://your-arty-address", text: $typed)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled(true)
                        .keyboardType(.URL)
                        .onSubmit(submitTyped)
                    Button("Connect", action: submitTyped)
                    Button("Scan QR code") { scanning = true }
                }
                if let problem {
                    Section { Text(problem).foregroundColor(.red) }
                }
            }
            .navigationTitle("Set up Arty")
        }
        .navigationViewStyle(.stack)
        .sheet(isPresented: $scanning) {
            QRScannerView(onCode: handleScanned, onCancel: { scanning = false })
        }
        .alert("Unencrypted address", isPresented: Binding(get: { pending != nil }, set: { if !$0 { pending = nil } })) {
            Button("Use it anyway") {
                if let pending { server.save(pending) }
                pending = nil
            }
            Button("Cancel", role: .cancel) { pending = nil }
        } message: {
            Text(pending?.warning ?? "")
        }
    }

    private func submitTyped() {
        accept(parseServerAddress(typed))
    }

    private func handleScanned(_ code: String) {
        scanning = false
        accept(targetFromScannedCode(code))
    }

    private func accept(_ result: Result<ServerTarget, AddressError>) {
        switch result {
        case .failure(let error):
            problem = error.message
        case .success(let chosen):
            problem = nil
            if chosen.warning == nil { server.save(chosen) } else { pending = chosen }
        }
    }
}
