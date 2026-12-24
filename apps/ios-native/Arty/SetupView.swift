import SwiftUI

private let reasonsNotToSave: Set<FailureReason> = [.refused, .notArty, .accessLapsed]

private enum Plan: Identifiable {
    case keys(ServerTarget, Credentials)
    case link(ServerTarget, LinkOffer)

    var target: ServerTarget {
        switch self {
        case .keys(let target, _), .link(let target, _): return target
        }
    }

    var id: String { target.origin }

    var question: String {
        "Link this iPhone with Arty at \(target.origin)?" + (target.warning.map { "\n\n" + $0 } ?? "")
    }
}

struct SetupView: View {
    var body: some View {
        NavigationView {
            SetupForm(onSaved: {}).navigationTitle("Set up Arty")
        }
        .navigationViewStyle(.stack)
    }
}

struct SetupForm: View {
    @EnvironmentObject private var server: ServerStore
    let onSaved: () -> Void
    @State private var address = ""
    @State private var key = ""
    @State private var accessId = ""
    @State private var accessSecret = ""
    @State private var problem: String?
    @State private var plan: Plan?
    @State private var isScanning = false
    @State private var scanned: String?
    @State private var isWorking = false

    var body: some View {
        Form {
            Section(header: Text("Link with a code"), footer: Text("On your computer, open Arty's tray menu and choose Link a phone.")) {
                Button("Scan the code") { isScanning = true }
            }
            Section(header: Text("Or type it"), footer: Text("The access id and secret are only needed away from home, when a Cloudflare access page stands in front of Arty. The keys are kept in this iPhone's Keychain.")) {
                plainField("https://your-arty-address", $address).keyboardType(.URL)
                SecureField("App key", text: $key)
                plainField("Access id", $accessId)
                SecureField("Access secret", text: $accessSecret)
                Button("Connect", action: submitTyped)
            }
            if isWorking { Section { ProgressView("Asking Arty...") } }
            if let problem { Section { Text(problem).foregroundColor(.red) } }
        }
        .disabled(isWorking)
        .sheet(isPresented: $isScanning, onDismiss: readScanned) {
            QRScannerView(onCode: closeScanner, onCancel: { isScanning = false })
        }
        .alert("Link with Arty", isPresented: Binding(get: { plan != nil }, set: { if !$0 { plan = nil } }), presenting: plan) { chosen in
            Button("Link") { carryOut(chosen) }
            Button("Cancel", role: .cancel) {}
        } message: { chosen in
            Text(chosen.question)
        }
    }

    private func plainField(_ title: String, _ text: Binding<String>) -> some View {
        TextField(title, text: text).textInputAutocapitalization(.never).autocorrectionDisabled(true)
    }

    private func submitTyped() {
        problem = nil
        switch (parseServerAddress(address), checkedCredentials(key: key, accessId: accessId, accessSecret: accessSecret)) {
        case (.failure(let error), _): problem = error.message
        case (_, .failure(let error)): problem = error.message
        case (.success(let target), .success(let credentials)): plan = .keys(target, credentials)
        }
    }

    private func closeScanner(with code: String) {
        scanned = code
        isScanning = false
    }

    private func readScanned() {
        guard let code = scanned else { return }
        scanned = nil
        problem = nil
        switch readSetupCode(code) {
        case .failure(let error): problem = error.message
        case .success(.address(let target)):
            address = target.origin
            problem = "That code has only the address in it. Type the app key too."
        case .success(.keys(let target, let credentials)): plan = .keys(target, credentials)
        case .success(.link(let target, let offer)): plan = .link(target, offer)
        }
    }

    private func carryOut(_ chosen: Plan) {
        isWorking = true
        Task { @MainActor in
            defer { isWorking = false }
            do {
                try server.save(try await connection(for: chosen))
                AppParts.shared.notifier.askPermission()
                onSaved()
            } catch {
                problem = words(for: error)
            }
        }
    }

    private func connection(for chosen: Plan) async throws -> Connection {
        switch chosen {
        case .link(let target, let offer): return try await linkPhone(target: target, offer: offer)
        case .keys(let target, let credentials):
            let made = Connection(origin: target.origin, credentials: credentials)
            if let failure = await problemWith(made), reasonsNotToSave.contains(failure.reason) { throw failure }
            return made
        }
    }

    private func problemWith(_ connection: Connection) async -> ServerFailure? {
        let client = ServerClient(connection: connection)
        defer { client.close() }
        return await withCheckedContinuation { waiting in
            DispatchQueue.main.async { client.probe { waiting.resume(returning: $0) } }
        }
    }
}
