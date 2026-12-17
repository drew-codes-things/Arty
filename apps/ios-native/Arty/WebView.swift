import SwiftUI
import WebKit

private let cancelledLoadCode = NSURLErrorCancelled

struct ArtyWebView: UIViewRepresentable {
    let target: ServerTarget
    let reloadToken: Int
    @Binding var loadError: String?

    func makeCoordinator() -> Coordinator {
        Coordinator(origin: target.origin, pageURL: target.pageURL, loadError: $loadError)
    }

    func makeUIView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.allowsInlineMediaPlayback = true
        configuration.mediaTypesRequiringUserActionForPlayback = []
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsBackForwardNavigationGestures = true
        let refresh = UIRefreshControl()
        refresh.addTarget(context.coordinator, action: #selector(Coordinator.reload), for: .valueChanged)
        view.scrollView.refreshControl = refresh
        context.coordinator.webView = view
        context.coordinator.reloadToken = reloadToken
        view.load(URLRequest(url: target.pageURL))
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        let coordinator = context.coordinator
        coordinator.loadError = $loadError
        if coordinator.origin != target.origin {
            coordinator.origin = target.origin
            coordinator.pageURL = target.pageURL
            coordinator.reloadToken = reloadToken
            view.load(URLRequest(url: target.pageURL))
        } else if coordinator.reloadToken != reloadToken {
            coordinator.reloadToken = reloadToken
            coordinator.reload()
        }
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        var origin: String
        var pageURL: URL
        var reloadToken = 0
        var loadError: Binding<String?>
        weak var webView: WKWebView?

        init(origin: String, pageURL: URL, loadError: Binding<String?>) {
            self.origin = origin
            self.pageURL = pageURL
            self.loadError = loadError
        }

        @objc func reload() {
            guard let view = webView else { return }
            if view.url == nil {
                view.load(URLRequest(url: pageURL))
            } else {
                view.reload()
            }
        }

        private func finishLoading(_ view: WKWebView, failure: Error?) {
            view.scrollView.refreshControl?.endRefreshing()
            guard let failure else {
                loadError.wrappedValue = nil
                return
            }
            if (failure as NSError).code == cancelledLoadCode { return }
            loadError.wrappedValue = "Arty couldn't load the page from your server. \(failure.localizedDescription)"
        }

        private func isCurrentPageSameOrigin(_ view: WKWebView) -> Bool {
            guard let url = view.url else { return false }
            return isSameOrigin(url, as: origin)
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = navigationAction.request.url else { return decisionHandler(.cancel) }
            let decision = decideLink(url, origin: origin)
            let isMainFrame = navigationAction.targetFrame?.isMainFrame ?? true
            switch decision {
            case .loadInApp:
                decisionHandler(.allow)
            case .openInSafari where isMainFrame:
                UIApplication.shared.open(url)
                decisionHandler(.cancel)
            case .openInSafari, .refuse:
                decisionHandler(.cancel)
            }
        }

        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            guard let url = navigationAction.request.url else { return nil }
            switch decideLink(url, origin: origin) {
            case .loadInApp:
                webView.load(navigationAction.request)
            case .openInSafari:
                UIApplication.shared.open(url)
            case .refuse:
                break
            }
            return nil
        }

        func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                     initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                     decisionHandler: @escaping (WKPermissionDecision) -> Void) {
            let requesterAllowed = isSameOrigin(scheme: origin.protocol, host: origin.host,
                                                port: origin.port == 0 ? nil : origin.port, origin: self.origin)
            decisionHandler(requesterAllowed && isCurrentPageSameOrigin(webView) ? .grant : .deny)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            finishLoading(webView, failure: nil)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            finishLoading(webView, failure: error)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            finishLoading(webView, failure: error)
        }
    }
}
