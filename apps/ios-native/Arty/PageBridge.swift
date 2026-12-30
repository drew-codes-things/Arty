import UIKit
import WebKit

let bridgeName = "arty"
private let biggestBody: UInt64 = 100 * 1024 * 1024
private let refusal = "Arty's app doesn't take that request."

#if compiler(>=6.0)
typealias PageReply = @MainActor @Sendable (Any?, String?) -> Void
#else
typealias PageReply = (Any?, String?) -> Void
#endif

final class PageBridge: NSObject, WKScriptMessageHandlerWithReply {
    private let parts: AppParts
    private let client: ServerClient
    private let dictation = SpeechListener(user: .dictation)
    private var calls: [String: ServerCall] = [:]
    weak var webView: WKWebView?

    init(parts: AppParts, client: ServerClient) {
        self.parts = parts
        self.client = client
        super.init()
        try? FileManager.default.removeItem(at: Self.bodyFolder)
        dictation.onHeard = { [weak self] text, isWhole in
            self?.tell(["kind": "listening", "state": isWhole ? "final" : "partial", "text": text])
        }
        dictation.onFailure = { [weak self] failure in self?.tell(["kind": "listening", "state": "error", "text": failure.words]) }
        parts.inbox.onAdd = { [weak self] in self?.tell(["kind": "inbox"]) }
        parts.lectures.onChange = { [weak self] state in self?.tell(state.merging(["kind": "lecture"]) { $1 }) }
    }

    private static var bodyFolder: URL { FileManager.default.temporaryDirectory.appendingPathComponent("bodies", isDirectory: true) }

    func tell(_ event: [String: Any]) {
        webView?.callAsyncJavaScript("globalThis.artyNative?.receive(event)", arguments: ["event": event], in: nil, in: .page, completionHandler: nil)
    }

    func close() {
        calls.values.forEach { $0.cancel() }
        calls = [:]
        dictation.stop()
        parts.stopReading()
    }

    func pageWasLost() {
        close()
        try? FileManager.default.removeItem(at: Self.bodyFolder)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping PageReply) {
        let origin = message.frameInfo.securityOrigin
        guard mayUseBridge(scheme: origin.protocol, host: origin.host, isMainFrame: message.frameInfo.isMainFrame),
              let asked = message.body as? [String: Any], let kind = asked["kind"] as? String else { return replyHandler(nil, refusal) }
        do {
            try handle(kind, asked, replyHandler)
        } catch {
            replyHandler(nil, words(for: error))
        }
    }

    private func handle(_ kind: String, _ asked: [String: Any], _ reply: @escaping PageReply) throws {
        switch kind {
        case "request": try request(asked)
        case "body": try addToBody(asked)
        case "cancel": try cancel(asked)
        case "probe": return probe(reply)
        case "inbox": return reply(["items": parts.inbox.forPage], nil)
        case "inboxDone": parts.inbox.remove(asked["ids"] as? [String] ?? [])
        case "standing": stands(asked)
        case "listen": listen()
        case "stopListening": dictation.finish()
        case "speak": try speak(asked["text"] as? String ?? "", continues: asked["continues"] as? Bool ?? false)
        case "startCall": try startCall(asked)
        case "copy": UIPasteboard.general.string = asked["text"] as? String ?? ""
        case "shareFile": try shareFile(asked)
        case "lecture": return lecture(asked, reply)
        case "openSettings": parts.screen.sheet = .settings
        case "openArtyBox": try openArtyBox()
        case "forget": parts.forget(everything: asked["everything"] as? Bool ?? false)
        default: return reply(nil, refusal)
        }
        reply(nil, nil)
    }

    private func bodyFile(_ asked: [String: Any]) throws -> URL {
        guard let id = asked["id"] as? String, isRequestId(id) else { throw SetupProblem(message: refusal) }
        return Self.bodyFolder.appendingPathComponent(id)
    }

    private func addToBody(_ asked: [String: Any]) throws {
        let place = try bodyFile(asked)
        guard let text = asked["data"] as? String, let piece = Data(base64Encoded: text) else { throw SetupProblem(message: refusal) }
        try FileManager.default.createDirectory(at: Self.bodyFolder, withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: place.path) { FileManager.default.createFile(atPath: place.path, contents: nil) }
        let file = try FileHandle(forWritingTo: place)
        defer { try? file.close() }
        let size = try file.seekToEnd()
        guard size + UInt64(piece.count) <= biggestBody else { throw SetupProblem(message: "That file is too big for Arty.") }
        try file.write(contentsOf: piece)
    }

    private func cancel(_ asked: [String: Any]) throws {
        let file = try bodyFile(asked)
        calls.removeValue(forKey: file.lastPathComponent)?.cancel()
        try? FileManager.default.removeItem(at: file)
    }

    private func request(_ asked: [String: Any]) throws {
        guard let wanted = PageRequest(asked) else { throw SetupProblem(message: refusal) }
        let file = wanted.hasBody ? try bodyFile(asked) : nil
        let body = file.map { ServerClient.Body.file($0) } ?? wanted.text.map { ServerClient.Body.data(Data($0.utf8)) } ?? .empty
        let id = wanted.id
        calls[id] = client.start(wanted.method, wanted.path, headers: wanted.headers, body: body, typedKey: wanted.typedKey, onHead: { [weak self] head in
            self?.tell(["kind": "head", "id": id, "status": head.statusCode, "headers": headersForPage(head.allHeaderFields)])
        }, onData: { [weak self] data in
            self?.tell(["kind": "chunk", "id": id, "data": data.base64EncodedString()])
        }, onEnd: { [weak self] failure in
            if let file { try? FileManager.default.removeItem(at: file) }
            self?.calls[id] = nil
            if let failure {
                self?.tell(["kind": "failed", "id": id, "reason": failure.reason.rawValue, "message": failure.message, "neverSent": failure.neverSent])
            } else {
                self?.tell(["kind": "end", "id": id])
            }
        })
    }

    private func probe(_ reply: @escaping PageReply) {
        client.probe { failure in
            reply(["reason": (failure?.reason ?? .ok).rawValue, "message": failure?.message ?? ""], nil)
        }
    }

    private func stands(_ asked: [String: Any]) {
        let waiting = asked["waiting"] as? [String: Any]
        let job = (waiting?["id"] as? String).map { WaitingJob(id: $0, title: waiting?["title"] as? String ?? "") }
        parts.notifier.pageStands(isHidden: asked["hidden"] as? Bool ?? false, quiet: asked["quietCategories"] as? [String] ?? [],
                                  waiting: job, lastUpdate: asked["lastUpdate"] as? Int ?? 0)
    }

    private func openArtyBox() throws {
        dictation.stop()
        parts.stopReading()
        try AudioOwner.shared.claim(.artyBox)
        parts.screen.isArtyBoxOpen = true
    }

    private func listen() {
        parts.stopReading()
        dictation.start(.oneSentence)
    }

    private func speak(_ text: String, continues: Bool) throws {
        if !continues { parts.stopReading() }
        if text.isEmpty || parts.call.isActive { return }
        try AudioOwner.shared.begin(.reading)
        parts.speaker.say(text)
    }

    private func startCall(_ asked: [String: Any]) throws {
        guard let talk = CallTalk(chat: asked["chat"] as? String ?? "", body: asked["body"] as? [String: Any] ?? [:]) else { throw SetupProblem(message: refusal) }
        dictation.stop()
        parts.stopReading()
        try parts.call.start(talk, client: client)
    }

    private func shareFile(_ asked: [String: Any]) throws {
        let body = try bodyFile(asked)
        let given = (asked["name"] as? String ?? "").components(separatedBy: CharacterSet(charactersIn: "/\\:\0")).joined(separator: "-")
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let place = folder.appendingPathComponent(given.isEmpty || given.hasPrefix(".") ? "file" + given : given)
        try FileManager.default.moveItem(at: body, to: place)
        parts.screen.sheet = .share(place)
    }

    private func lecture(_ asked: [String: Any], _ reply: @escaping PageReply) {
        let lectures = parts.lectures
        let id = asked["id"] as? String ?? ""
        let answer = { (problem: String?) in problem == nil ? reply(lectures.forPage, nil) : reply(nil, problem) }
        switch asked["action"] as? String {
        case "list": answer(nil)
        case "start":
            dictation.stop()
            parts.stopReading()
            lectures.start(title: asked["title"] as? String ?? "", answer)
        case "stop":
            lectures.stop()
            answer(nil)
        case "delete":
            do {
                try lectures.delete(id)
                answer(nil)
            } catch {
                answer(words(for: error))
            }
        case "send":
            Task { @MainActor in
                do {
                    try await lectures.send(id, with: client)
                    answer(nil)
                } catch {
                    answer(words(for: error))
                }
            }
        default: answer(refusal)
        }
    }
}
