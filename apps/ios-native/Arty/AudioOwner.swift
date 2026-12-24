import AVFoundation

private let settleTime: TimeInterval = 0.4

final class AudioOwner {
    static let shared = AudioOwner()

    private var users = AudioUsers()

    func claim(_ user: AudioUser) throws {
        if let refusal = users.add(user) { throw SetupProblem(message: refusal) }
    }

    func begin(_ user: AudioUser) throws {
        let isNew = !users.isRunning(user)
        try claim(user)
        do {
            try setSession(for: user)
        } catch {
            if isNew { end(user) }
            throw error
        }
    }

    func end(_ user: AudioUser) {
        guard users.remove(user) else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + settleTime) {
            if self.users.needSession { return }
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    private func setSession(for user: AudioUser) throws {
        let session = AVAudioSession.sharedInstance()
        switch user {
        case .artyBox: return
        case .call: try session.setCategory(.playAndRecord, mode: .voiceChat, options: [.defaultToSpeaker, .allowBluetooth])
        case .dictation, .artyBoxVoice: try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth, .duckOthers])
        case .lecture: try session.setCategory(.playAndRecord, mode: .default, options: [.allowBluetooth])
        case .reading: try session.setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
        }
        try session.setActive(true)
    }
}
