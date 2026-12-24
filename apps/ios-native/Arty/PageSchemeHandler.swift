import Foundation
import WebKit

private let foundStatus = 200
private let missingStatus = 404

func answer(_ task: WKURLSchemeTask, status: Int, headers: [String: String], body: Data) {
    guard let url = task.request.url, let head = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers) else {
        return task.didFailWithError(URLError(.badServerResponse))
    }
    task.didReceive(head)
    task.didReceive(body)
    task.didFinish()
}

final class PageSchemeHandler: NSObject, WKURLSchemeHandler {
    private func file(for url: URL) -> (place: URL, type: String)? {
        guard url.host == appHost, let path = URLComponents(url: url, resolvingAgainstBaseURL: false)?.percentEncodedPath else { return nil }
        if let id = sharedFileId(inPath: path) { return Inbox.sharedFile(id).map { (place: $0, type: contentType(ofFile: "")) } }
        guard let name = bundledFile(for: path.isEmpty ? "/" : path), let folder = Bundle.main.resourceURL else { return nil }
        return (folder.appendingPathComponent(name), contentType(ofFile: name))
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard task.request.httpMethod == "GET", let url = task.request.url, let found = file(for: url),
              let body = try? Data(contentsOf: found.place, options: .mappedIfSafe) else {
            return answer(task, status: missingStatus, headers: pageHeaders(contentType: "text/plain", length: 0), body: Data())
        }
        answer(task, status: foundStatus, headers: pageHeaders(contentType: found.type, length: body.count), body: body)
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}
