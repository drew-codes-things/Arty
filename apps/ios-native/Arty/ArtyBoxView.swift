import SwiftUI
import WebKit

private let voiceHandlerName = "artyBoxVoice"
private let readSize = 64 * 1024

private func bodyOf(_ request: URLRequest) -> Data {
    if let body = request.httpBody { return body }
    guard let stream = request.httpBodyStream else { return Data() }
    var body = Data()
    var piece = [UInt8](repeating: 0, count: readSize)
    stream.open()
    defer { stream.close() }
    while case let count = stream.read(&piece, maxLength: readSize), count > 0 { body.append(contentsOf: piece[0..<count]) }
    return body
}

final class ArtyBoxSchemeHandler: NSObject, WKURLSchemeHandler {
    private let client: ServerClient
    private var calls: [ObjectIdentifier: ServerCall] = [:]

    init(client: ServerClient) {
        self.client = client
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        let request = task.request
        let method = request.httpMethod ?? "GET"
        guard let url = request.url, url.host == appHost, let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            return task.didFailWithError(URLError(.badURL))
        }
        let path = parts.percentEncodedPath
        let access = artyBoxAccess(method: method, path: path, hasQuery: parts.percentEncodedQuery != nil)
        if access == .refuse { return answer(task, status: 404, headers: ["Content-Type": "text/plain"], body: Data()) }
        let query = parts.percentEncodedQuery.map { "?" + $0 } ?? ""
        let id = ObjectIdentifier(task)
        let body = bodyOf(request)
        calls[id] = client.start(method, path + query, headers: artyBoxHeaders(request.allHTTPHeaderFields ?? [:]), body: body.isEmpty ? .empty : .data(body), keyUse: access.keyUse, onHead: { head in
            var headers = headersForPage(head.allHeaderFields)
            headers["Content-Security-Policy"] = artyBoxPolicy
            headers["X-Content-Type-Options"] = "nosniff"
            headers["Referrer-Policy"] = "no-referrer"
            guard let shown = HTTPURLResponse(url: url, statusCode: passableStatus(head.statusCode), httpVersion: "HTTP/1.1", headerFields: headers) else { return }
            task.didReceive(shown)
        }, onData: { task.didReceive($0) }, onEnd: { [weak self] failure in
            self?.calls[id] = nil
            if let failure { return task.didFailWithError(NSError(domain: "Arty", code: 0, userInfo: [NSLocalizedDescriptionKey: failure.message])) }
            task.didFinish()
        })
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {
        calls.removeValue(forKey: ObjectIdentifier(task))?.cancel()
    }

    func close() {
        calls.values.forEach { $0.cancel() }
        calls = [:]
    }
}

struct ArtyBoxView: View {
    let client: ServerClient
    let close: () -> Void
    @State private var problem: String?

    var body: some View {
        NavigationView {
            ZStack {
                ArtyBoxPage(client: client, problem: $problem).ignoresSafeArea(edges: .bottom)
                if let problem { Text(problem).padding(24).frame(maxWidth: .infinity, maxHeight: .infinity).background(Color(UIColor.systemBackground)) }
            }
            .navigationTitle("ArtyBox")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done", action: close) }
        }
        .navigationViewStyle(.stack)
    }
}

private struct ArtyBoxPage: UIViewRepresentable {
    let client: ServerClient
    @Binding var problem: String?

    func makeCoordinator() -> Coordinator { Coordinator(client: client, problem: $problem) }

    func makeUIView(context: Context) -> WKWebView {
        let coordinator = context.coordinator
        let settings = WKWebViewConfiguration()
        settings.allowsInlineMediaPlayback = true
        settings.mediaTypesRequiringUserActionForPlayback = []
        settings.setURLSchemeHandler(coordinator.pages, forURLScheme: artyBoxScheme)
        settings.userContentController.add(coordinator, contentWorld: .page, name: voiceHandlerName)
        settings.userContentController.addUserScript(WKUserScript(source: artyBoxVoiceScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let view = WKWebView(frame: .zero, configuration: settings)
        view.navigationDelegate = coordinator
        view.uiDelegate = coordinator
        coordinator.view = view
        let shown = $problem
        withoutWebContent(view.configuration) { [weak view] failure in
            shown.wrappedValue = failure
            guard failure == nil, let start = URL(string: artyBoxAddress) else { return }
            view?.load(URLRequest(url: start))
        }
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {}

    static func dismantleUIView(_ view: WKWebView, coordinator: Coordinator) {
        coordinator.close()
        view.configuration.userContentController.removeAllScriptMessageHandlers()
        view.stopLoading()
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        let pages: ArtyBoxSchemeHandler
        private let problem: Binding<String?>
        private let listener = SpeechListener(user: .artyBoxVoice)
        weak var view: WKWebView?

        init(client: ServerClient, problem: Binding<String?>) {
            pages = ArtyBoxSchemeHandler(client: client)
            self.problem = problem
            super.init()
            listener.onHeard = { [weak self] text, isWhole in self?.reply(isWhole ? .final(text) : .partial(text)) }
            listener.onFailure = { [weak self] failure in self?.reply(.error(failure.artyBoxReason)) }
        }

        func close() {
            listener.stop()
            pages.close()
            AudioOwner.shared.end(.artyBox)
        }

        private func reply(_ reply: VoiceReply) {
            view?.callAsyncJavaScript("window.ArtyBoxVoice.hear(data)", arguments: ["data": reply.json], in: nil, in: .page, completionHandler: nil)
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            let origin = message.frameInfo.securityOrigin
            guard message.frameInfo.isMainFrame, origin.protocol == artyBoxScheme, origin.host == appHost else { return }
            switch message.body as? String {
            case "start": if !listener.isListening { listener.start(.untilStopped) }
            case "stop": listener.finish()
            default: break
            }
        }

        @MainActor
        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let url = navigationAction.request.url else { return .cancel }
            return isArtyBoxPage(url) && navigationAction.targetFrame?.isMainFrame == true ? .allow : .cancel
        }

        @MainActor
        func webView(_ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
                     initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType) async -> WKPermissionDecision {
            .deny
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            let failure = error as NSError
            if !isCancelledLoad(domain: failure.domain, code: failure.code) { problem.wrappedValue = "ArtyBox can't be opened: \(failure.localizedDescription)" }
        }
    }
}
