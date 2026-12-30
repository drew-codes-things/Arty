import Foundation
import Network

private let longestSilence: TimeInterval = 330
private let shortTimeout: TimeInterval = 45
private let firstErrorStatus = 400
private let refusedStatuses: Set<Int> = [401, 403]
private let probePath = "/v1/tasks?limit=1"

struct ServerAnswerError: LocalizedError {
    let status: Int
    let message: String
    let isFromArty: Bool
    var errorDescription: String? { message }
}

final class ServerCall {
    fileprivate var task: URLSessionTask?
    fileprivate var isOver = false
    fileprivate let onHead: (HTTPURLResponse) -> Void
    fileprivate let onData: (Data) -> Void
    fileprivate let onEnd: (ServerFailure?) -> Void

    fileprivate init(onHead: @escaping (HTTPURLResponse) -> Void, onData: @escaping (Data) -> Void, onEnd: @escaping (ServerFailure?) -> Void) {
        self.onHead = onHead
        self.onData = onData
        self.onEnd = onEnd
    }

    func cancel() {
        isOver = true
        task?.cancel()
    }

    fileprivate func finish(_ failure: ServerFailure?) {
        guard !isOver else { return }
        isOver = true
        onEnd(failure)
    }
}

final class ServerClient: NSObject, URLSessionDataDelegate {
    enum Body {
        case empty
        case data(Data)
        case file(URL)
    }

    let connection: Connection
    private var calls: [Int: ServerCall] = [:]
    private var identity = IdentityMemory()
    private let network = NWPathMonitor()
    private var isClosed = false
    private lazy var session: URLSession = {
        let settings = URLSessionConfiguration.ephemeral
        settings.httpCookieStorage = nil
        settings.urlCache = nil
        settings.requestCachePolicy = .reloadIgnoringLocalCacheData
        settings.waitsForConnectivity = false
        settings.timeoutIntervalForRequest = longestSilence
        return URLSession(configuration: settings, delegate: self, delegateQueue: .main)
    }()

    init(connection: Connection) {
        self.connection = connection
        super.init()
        network.pathUpdateHandler = { [weak self] _ in self?.identity.forget() }
        network.start(queue: .main)
    }

    func close() {
        isClosed = true
        network.cancel()
        session.invalidateAndCancel()
    }

    private var isPlainHttp: Bool { connection.origin.hasPrefix("http://") }

    private func urlRequest(_ method: String, _ path: String, headers: [String: String], keyUse: KeyUse, typedKey: String?) -> URLRequest? {
        guard let url = serverURL(origin: connection.origin, path: path) else { return nil }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.httpShouldHandleCookies = false
        let sender = credentialsToSend(connection.credentials, typedKey: typedKey)
        let own = credentialHeaders(sender, for: keyUse, isPlainHttp: isPlainHttp)
        for (name, value) in headers.merging(own, uniquingKeysWith: { $1 }) { request.setValue(value, forHTTPHeaderField: name) }
        return request
    }

    @discardableResult
    func start(_ method: String, _ path: String, headers: [String: String] = [:], body: Body = .empty, keyUse: KeyUse = .withKey,
               typedKey: String? = nil, onHead: @escaping (HTTPURLResponse) -> Void, onData: @escaping (Data) -> Void,
               onEnd: @escaping (ServerFailure?) -> Void) -> ServerCall {
        let call = ServerCall(onHead: onHead, onData: onData, onEnd: onEnd)
        guard let request = urlRequest(method, path, headers: headers, keyUse: keyUse, typedKey: typedKey) else {
            call.finish(ServerFailure(reason: .unreachable, message: "That address can't be asked for.", neverSent: true))
            return call
        }
        guard keyUse != .open && isPlainHttp && !identity.isFresh(at: Date()) else {
            begin(call, request, body)
            return call
        }
        proveIdentity { [weak self] failure in
            if let failure { return call.finish(failure) }
            guard let self, !call.isOver else { return }
            self.begin(call, request, body)
        }
        return call
    }

    private func begin(_ call: ServerCall, _ request: URLRequest, _ body: Body) {
        if isClosed { return call.finish(ServerFailure(reason: .unreachable, message: "This iPhone was linked again. Try once more.", neverSent: true)) }
        let task: URLSessionTask
        switch body {
        case .empty: task = session.dataTask(with: request)
        case .data(let data): task = session.uploadTask(with: request, from: data)
        case .file(let url): task = session.uploadTask(with: request, fromFile: url)
        }
        call.task = task
        calls[task.taskIdentifier] = call
        task.resume()
    }

    private func proveIdentity(_ done: @escaping (ServerFailure?) -> Void) {
        let nonce = newNonce()
        var status = 0
        var body = Data()
        start("GET", "\(identityPath)?nonce=\(nonce)", keyUse: .open, onHead: { status = $0.statusCode }, onData: { body.append($0) }, onEnd: { [weak self] failure in
            if let failure {
                return done(ServerFailure(reason: failure.reason, message: failure.message, neverSent: true))
            }
            let problem = identityFailure(status: status, body: body, key: self?.connection.credentials.key ?? "", nonce: nonce)
            if problem == nil { self?.identity.proven(at: Date()) }
            done(problem)
        })
    }

    func probe(_ done: @escaping (ServerFailure?) -> Void) {
        proveIdentity { [weak self] failure in
            if let failure { return done(failure) }
            var status = 0
            self?.start("GET", probePath, onHead: { status = $0.statusCode }, onData: { _ in }, onEnd: { failure in
                let isRefused = failure == nil && refusedStatuses.contains(status)
                done(isRefused ? ServerFailure(reason: .refused, message: "Arty refused this iPhone's key.", neverSent: false) : failure)
            })
        }
    }

    func ask(_ method: String, _ path: String, json: [String: Any]? = nil, headers: [String: String] = [:], file: URL? = nil,
             keyUse: KeyUse = .withKey, timeout: TimeInterval = shortTimeout) async throws -> [String: Any] {
        var sent = headers.merging(["Accept": "application/json"]) { given, _ in given }
        var body = file.map { Body.file($0) } ?? .empty
        if let json {
            sent["Content-Type"] = "application/json"
            body = .data(try JSONSerialization.data(withJSONObject: json))
        }
        return try await withCheckedThrowingContinuation { (waiting: CheckedContinuation<[String: Any], Error>) in
            DispatchQueue.main.async {
                self.collect(method, path, headers: sent, body: body, keyUse: keyUse, timeout: timeout) { waiting.resume(with: $0) }
            }
        }
    }

    private func collect(_ method: String, _ path: String, headers: [String: String], body: Body, keyUse: KeyUse, timeout: TimeInterval,
                         _ done: @escaping (Result<[String: Any], Error>) -> Void) {
        var status = 0
        var received = Data()
        var isAnswered = false
        let answer = { (result: Result<[String: Any], Error>) in
            if isAnswered { return }
            isAnswered = true
            done(result)
        }
        let call = start(method, path, headers: headers, body: body, keyUse: keyUse, onHead: { status = $0.statusCode }, onData: { received.append($0) }, onEnd: { failure in
            if let failure { return answer(.failure(failure)) }
            let object = (try? JSONSerialization.jsonObject(with: received)) as? [String: Any]
            if status < firstErrorStatus { return answer(.success(object ?? [:])) }
            let words = (object?["error"] as? [String: Any])?["message"] as? String
            answer(.failure(ServerAnswerError(status: status, message: words ?? "Arty answered with an error (HTTP \(status)).", isFromArty: words != nil)))
        })
        DispatchQueue.main.asyncAfter(deadline: .now() + timeout) {
            if isAnswered { return }
            call.cancel()
            answer(.failure(ServerFailure(reason: .unreachable, message: "Arty took too long to answer.", neverSent: false)))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        guard let call = calls[dataTask.taskIdentifier], !call.isOver, let head = response as? HTTPURLResponse else { return completionHandler(.cancel) }
        if isRedirect(head.statusCode) {
            call.finish(redirectFailure(location: head.value(forHTTPHeaderField: "Location")))
            return completionHandler(.cancel)
        }
        if refusedStatuses.contains(head.statusCode) { identity.forget() }
        call.onHead(head)
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard let call = calls[dataTask.taskIdentifier], !call.isOver else { return }
        call.onData(data)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let call = calls.removeValue(forKey: task.taskIdentifier) else { return }
        call.finish(error.map(connectionFailure))
    }
}
