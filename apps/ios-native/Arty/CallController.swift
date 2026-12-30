import AVFoundation
import Combine
import UIKit

private let pollSeconds: UInt64 = 1
private let callReportSeconds: UInt64 = 4 * 60
private let nanosecondsPerSecond: UInt64 = 1_000_000_000
private let millisecondsPerSecond: Double = 1000
private let longestAnswer: TimeInterval = 20 * 60
let lostJobStatuses: Set<Int> = [404, 410]
private let busyStatus = 429
private let firstServerError = 500

final class CallController: ObservableObject {
    @Published private(set) var isActive = false
    @Published private(set) var state = CallState()
    @Published private(set) var heard = ""
    @Published private(set) var lastReply = ""
    @Published private(set) var problem: String?
    @Published private(set) var askedAt: Date?

    private let listener = SpeechListener(user: .call)
    private let speaker = Speaker()
    private let inbox: Inbox
    private let store: ServerStore
    private var origin = ""
    private var isAway = false
    private var forgottenRounds = 0
    private var talk: CallTalk?
    private var answering: Task<Void, Never>?
    private var turnId = ""
    private var isAnswerComplete = true
    private var callReports: Task<Void, Never>?
    private var reportsTo: ServerClient?
    private var observers: [NSObjectProtocol] = []

    init(inbox: Inbox, store: ServerStore) {
        self.inbox = inbox
        self.store = store
        listener.onHeard = { [weak self] text, isWhole in self?.hear(text, isWhole: isWhole) }
        listener.onFailure = { [weak self] failure in self?.lostMicrophone(failure.words) }
        speaker.onSilent = { [weak self] in self?.wentSilent() }
    }

    func start(_ talk: CallTalk, client: ServerClient) throws {
        end()
        try AudioOwner.shared.claim(.call)
        self.talk = talk
        origin = client.connection.origin
        state = CallState()
        heard = ""
        lastReply = ""
        problem = nil
        isActive = true
        UIApplication.shared.isIdleTimerDisabled = true
        observe()
        reportsTo = client
        reportCall(isGoingOn: true)
        listener.isPaused = false
        listener.start(.call)
    }

    func end() {
        guard isActive else { return }
        isActive = false
        observers.forEach { NotificationCenter.default.removeObserver($0) }
        observers = []
        speaker.stop()
        listener.stop()
        askedAt = nil
        turnId = ""
        UIApplication.shared.isIdleTimerDisabled = false
        AudioOwner.shared.end(.call)
        reportCall(isGoingOn: false)
        reportsTo = nil
    }

    private func reportCall(isGoingOn: Bool) {
        guard let client = reportsTo else { return }
        let earlier = callReports
        earlier?.cancel()
        callReports = Task {
            await earlier?.value
            repeat {
                _ = try? await client.ask("POST", "/v1/check-ins/app", json: callReport(isInCall: isGoingOn))
                if isGoingOn { try? await Task.sleep(nanoseconds: callReportSeconds * nanosecondsPerSecond) }
            } while isGoingOn && !Task.isCancelled
        }
    }

    func dropAnswers() {
        forgottenRounds += 1
    }

    private func server(at origin: String) throws -> ServerClient {
        guard let client = store.client, client.connection.origin == origin else {
            throw SetupProblem(message: "This iPhone is no longer linked with the Arty that was answering.")
        }
        return client
    }

    func toggleMute() {
        state.setMuted(!state.isMuted)
        problem = nil
        listener.isPaused = state.isMuted
        if !state.isMuted && !listener.isListening { listener.start(.call) }
    }

    func interrupt() {
        act(state.interrupt())
    }

    private func observe() {
        let centre = NotificationCenter.default
        observers = [
            centre.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
                let kind = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                if kind == AVAudioSession.InterruptionType.began.rawValue { self?.end() }
            },
            centre.addObserver(forName: .AVAudioEngineConfigurationChange, object: nil, queue: .main) { [weak self] _ in
                self?.listener.restartIfStopped()
            },
        ]
    }

    private func lostMicrophone(_ words: String) {
        guard isActive else { return }
        problem = words
        state.setMuted(true)
    }

    private func hear(_ text: String, isWhole: Bool) {
        guard isActive else { return }
        act(state.hear(text, isWhole: isWhole))
    }

    private func act(_ step: CallStep) {
        switch step {
        case .none: break
        case .show(let words): heard = words
        case .stopSpeaking: stopAnswer()
        case .send(let words):
            heard = words
            ask(words)
        }
    }

    private func stopAnswer() {
        speaker.stop()
        let stopped = turnId
        turnId = ""
        askedAt = nil
        guard !isAnswerComplete, let client = try? server(at: origin) else { return }
        Task { _ = try? await client.ask("POST", "/v1/chat/turns/\(stopped)/stop", json: [:]) }
    }

    private func wentSilent() {
        guard isActive, isAnswerComplete else { return }
        state.finishedTurn()
    }

    private func ask(_ said: String) {
        guard let talk else { return }
        let origin = self.origin
        let id = UUID().uuidString.lowercased()
        let earlier = answering
        let round = forgottenRounds
        turnId = id
        isAnswerComplete = false
        askedAt = Date()
        problem = nil
        answering = Task { @MainActor [weak self] in
            await earlier?.value
            guard let self, round == self.forgottenRounds else { return }
            let current = self.talk.flatMap { $0.chat == talk.chat ? $0 : nil } ?? talk
            let body = current.body(asking: said, turnId: id, at: Date())
            do {
                let answer = try await self.answer(to: body, turn: id, origin: origin)
                if round != self.forgottenRounds { return }
                self.settle(chat: talk.chat, said: said, answer: answer, failed: false, turn: id)
            } catch {
                if round != self.forgottenRounds { return }
                self.settle(chat: talk.chat, said: said, answer: words(for: error), failed: true, turn: id)
            }
        }
    }

    @MainActor
    private func answer(to body: [String: Any], turn: String, origin: String) async throws -> String {
        let started = Date()
        let job = try await server(at: origin).ask("POST", "/v1/chat/jobs", json: body)["id"] as? String ?? ""
        var spoken = SpokenAnswer()
        while Date().timeIntervalSince(started) < longestAnswer {
            switch try await poll(job, server(at: origin)) {
            case .running(let speech, let busyLine):
                say(spoken.newWords(in: speech), turn: turn)
                sayWhileThinking(spoken.newBusyLine(busyLine), turn: turn)
            case .done(let answer, let speech):
                say(spoken.newWords(in: speech), turn: turn)
                return answer
            case .failed(let reason): throw SetupProblem(message: reason)
            }
            try await Task.sleep(nanoseconds: pollSeconds * nanosecondsPerSecond)
        }
        throw SetupProblem(message: "No answer after 20 minutes.")
    }

    @MainActor
    private func poll(_ job: String, _ client: ServerClient) async throws -> JobState {
        do {
            let answer = try await client.ask("GET", "/v1/chat/jobs/\(job)")
            noteAway(nil)
            return readJob(answer)
        } catch let error as ServerAnswerError where lostJobStatuses.contains(error.status) {
            throw SetupProblem(message: "Arty restarted before answering. Ask again.")
        } catch let error as ServerAnswerError where error.status < firstServerError && error.status != busyStatus {
            throw error
        } catch let failure as ServerFailure where failure.reason != .unreachable {
            noteAway(failure.message)
            return .running(speech: "")
        } catch {
            return .running(speech: "")
        }
    }

    private func noteAway(_ reason: String?) {
        guard isActive, reason != nil || isAway else { return }
        isAway = reason != nil
        problem = reason
    }

    private func say(_ words: String?, turn: String) {
        guard let words, isActive, turn == turnId else { return }
        askedAt = nil
        lastReply = words
        state.speak(words)
        speaker.say(words)
    }

    private func sayWhileThinking(_ words: String?, turn: String) {
        guard let words, isActive, turn == turnId else { return }
        state.speakWhileThinking(words)
        speaker.say(words)
    }

    private func settle(chat: String, said: String, answer: String, failed: Bool, turn: String) {
        inbox.add(InboxItem(type: "callTurn", chat: chat, said: said, answer: answer, failed: failed, time: Date().timeIntervalSince1970 * millisecondsPerSecond))
        if !failed && talk?.chat == chat { talk?.keep(said: said, answer: answer) }
        guard isActive, turn == turnId else { return }
        isAnswerComplete = true
        askedAt = nil
        if failed { problem = answer }
        if !speaker.isSpeaking { state.finishedTurn() }
    }
}
