import SwiftUI
import WebKit

private let rulesName = "arty-no-web"
private let pageBackground = UIColor(red: 0x19 / 255, green: 0x19 / 255, blue: 0x1C / 255, alpha: 1)

func withoutWebContent(_ settings: WKWebViewConfiguration, _ ready: @escaping (String?) -> Void) {
    WKContentRuleListStore.default().compileContentRuleList(forIdentifier: rulesName, encodedContentRuleList: blockWebContentRules) { rules, error in
        DispatchQueue.main.async {
            guard let rules else { return ready(error?.localizedDescription ?? "The page's rules could not be read.") }
            settings.userContentController.add(rules)
            ready(nil)
        }
    }
}

struct ArtyWebView: UIViewRepresentable {
    let parts: AppParts
    let client: ServerClient
    let isCovered: Bool
    @Binding var loadError: String?

    func makeCoordinator() -> Coordinator {
        Coordinator(bridge: PageBridge(parts: parts, client: client), loadError: $loadError)
    }

    func makeUIView(context: Context) -> WKWebView {
        let settings = WKWebViewConfiguration()
        settings.websiteDataStore = .default()
        settings.allowsInlineMediaPlayback = true
        settings.mediaTypesRequiringUserActionForPlayback = []
        settings.setURLSchemeHandler(PageSchemeHandler(), forURLScheme: appScheme)
        settings.userContentController.addScriptMessageHandler(context.coordinator.bridge, contentWorld: .page, name: bridgeName)
        if parts.store.addressChanged {
            settings.userContentController.addUserScript(WKUserScript(source: "globalThis.artyAddressChanged = true;", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        let view = WKWebView(frame: .zero, configuration: settings)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.isOpaque = false
        view.backgroundColor = pageBackground
        view.scrollView.backgroundColor = pageBackground
        view.scrollView.bounces = false
        context.coordinator.bridge.webView = view
        let problem = $loadError
        withoutWebContent(view.configuration) { [weak view] failure in
            problem.wrappedValue = failure
            guard failure == nil, let start = URL(string: appPageAddress) else { return }
            view?.load(URLRequest(url: start))
        }
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        if isCovered { view.setCameraCaptureState(.none, completionHandler: nil) }
    }

    static func dismantleUIView(_ view: WKWebView, coordinator: Coordinator) {
        coordinator.bridge.close()
        view.configuration.userContentController.removeAllScriptMessageHandlers()
        view.stopLoading()
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        let bridge: PageBridge
        private let loadError: Binding<String?>

        init(bridge: PageBridge, loadError: Binding<String?>) {
            self.bridge = bridge
            self.loadError = loadError
        }

        private func openOutside(_ url: URL) {
            UIApplication.shared.open(url)
        }

        private func showUnlessCancelled(_ error: Error) {
            let failure = error as NSError
            if !isCancelledLoad(domain: failure.domain, code: failure.code) { loadError.wrappedValue = failure.localizedDescription }
        }

        @MainActor
        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let url = navigationAction.request.url else { return .cancel }
            let decision = decideLink(url, isMainFrame: navigationAction.targetFrame?.isMainFrame ?? true)
            if decision == .openOutside { openOutside(url) }
            return decision == .loadInApp ? .allow : .cancel
        }

        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = navigationAction.request.url, decideLink(url, isMainFrame: true) == .openOutside { openOutside(url) }
            return nil
        }

        @MainActor
        func webView(_ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
                     initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType) async -> WKPermissionDecision {
            mayWatchThroughCamera(scheme: origin.protocol, isMainFrame: frame.isMainFrame, isCameraOnly: type == .camera) ? .grant : .deny
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            loadError.wrappedValue = nil
            webView.configuration.userContentController.removeAllUserScripts()
            AppParts.shared.store.addressChangeWasTold()
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            showUnlessCancelled(error)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            showUnlessCancelled(error)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            bridge.pageWasLost()
            webView.reload()
        }
    }
}
