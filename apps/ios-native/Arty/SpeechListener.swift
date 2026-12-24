import AVFoundation
import Speech

private let speechLocale = Locale(identifier: "en-GB")
private let sentenceSilence: TimeInterval = 1.3
private let silenceBeforeGivingUp: TimeInterval = 8
private let restartPause: TimeInterval = 0.3
private let tapFrames: AVAudioFrameCount = 1024

enum ListenFailure: Error {
    case notAllowed
    case unavailable
    case noMicrophone
    case inTheWay(String)

    var words: String {
        switch self {
        case .notAllowed: return "Arty needs the microphone and speech recognition. Allow both in the Settings app, under Arty."
        case .unavailable: return "This iPhone can't turn speech into text right now. Try again in a moment."
        case .noMicrophone: return "The microphone can't be used right now. Another app may be using it."
        case .inTheWay(let reason): return reason
        }
    }

    var artyBoxReason: String {
        switch self {
        case .notAllowed: return "not-allowed"
        case .unavailable: return "service-not-allowed"
        case .noMicrophone, .inTheWay: return "audio-capture"
        }
    }
}

final class SpeechListener {
    enum Manner {
        case oneSentence
        case untilStopped
        case call
    }

    var onHeard: (_ text: String, _ isWhole: Bool) -> Void = { _, _ in }
    var onFailure: (ListenFailure) -> Void = { _ in }

    private let user: AudioUser
    private let recognizer = SFSpeechRecognizer(locale: speechLocale)
    private var engine: AVAudioEngine?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var manner = Manner.oneSentence
    private var latest = ""
    private var round = 0
    private var silence: Timer?

    private(set) var isListening = false
    var isPaused = false

    init(user: AudioUser) {
        self.user = user
    }

    static func askPermission(_ done: @escaping (Bool) -> Void) {
        AVAudioSession.sharedInstance().requestRecordPermission { hasMicrophone in
            guard hasMicrophone else { return DispatchQueue.main.async { done(false) } }
            SFSpeechRecognizer.requestAuthorization { status in
                DispatchQueue.main.async { done(status == .authorized) }
            }
        }
    }

    func start(_ manner: Manner) {
        stop()
        self.manner = manner
        isListening = true
        round += 1
        let asked = round
        Self.askPermission { [weak self] allowed in
            guard let self, self.isListening, asked == self.round else { return }
            guard allowed else { return self.fail(.notAllowed) }
            self.startEngine()
        }
    }

    func stop() {
        isListening = false
        round += 1
        silence?.invalidate()
        silence = nil
        task?.cancel()
        task = nil
        request = nil
        latest = ""
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
        if user != .call { AudioOwner.shared.end(user) }
    }

    func restartIfStopped() {
        guard isListening, engine?.isRunning == false else { return }
        start(manner)
    }

    func finish() {
        guard isListening else { return }
        let said = latest
        stop()
        onHeard(said, true)
    }

    private func fail(_ failure: ListenFailure) {
        stop()
        onFailure(failure)
    }

    private func startEngine() {
        guard let recognizer, recognizer.isAvailable else { return fail(.unavailable) }
        let engine = AVAudioEngine()
        do {
            try AudioOwner.shared.begin(user)
            if manner == .call { try engine.inputNode.setVoiceProcessingEnabled(true) }
            let format = engine.inputNode.outputFormat(forBus: 0)
            guard format.sampleRate > 0, format.channelCount > 0 else { return fail(.noMicrophone) }
            engine.inputNode.installTap(onBus: 0, bufferSize: tapFrames, format: format) { [weak self] buffer, _ in
                guard let self, !self.isPaused else { return }
                self.request?.append(buffer)
            }
            engine.prepare()
            try engine.start()
        } catch let refusal as SetupProblem {
            return fail(.inTheWay(refusal.message))
        } catch {
            return fail(.noMicrophone)
        }
        self.engine = engine
        startRound(recognizer)
    }

    private func startRound(_ recognizer: SFSpeechRecognizer) {
        round += 1
        let current = round
        latest = ""
        task?.cancel()
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.taskHint = .dictation
        request.addsPunctuation = true
        request.requiresOnDeviceRecognition = recognizer.supportsOnDeviceRecognition
        self.request = request
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            DispatchQueue.main.async {
                guard let self, self.isListening, current == self.round else { return }
                if let result { self.heard(result.bestTranscription.formattedString, isLast: result.isFinal) }
                if error != nil && current == self.round { self.roundEnded() }
            }
        }
        if manner == .oneSentence { waitForSilence(silenceBeforeGivingUp) }
    }

    private func heard(_ text: String, isLast: Bool) {
        if !text.isEmpty { latest = text }
        if isLast { return sentenceEnded() }
        guard !text.isEmpty else { return }
        onHeard(text, false)
        if manner != .untilStopped { waitForSilence(sentenceSilence) }
    }

    private func waitForSilence(_ seconds: TimeInterval) {
        silence?.invalidate()
        silence = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in self?.sentenceEnded() }
    }

    private func sentenceEnded() {
        guard manner == .call else { return finish() }
        let said = latest
        if let recognizer { startRound(recognizer) }
        onHeard(said, true)
    }

    private func roundEnded() {
        guard manner == .call else { return finish() }
        let ended = round
        if !latest.isEmpty { return sentenceEnded() }
        DispatchQueue.main.asyncAfter(deadline: .now() + restartPause) { [weak self] in
            guard let self, self.isListening, ended == self.round, let recognizer = self.recognizer else { return }
            self.startRound(recognizer)
        }
    }
}
