import Foundation

enum AudioUser: CaseIterable {
    case lecture
    case call
    case artyBox
    case artyBoxVoice
    case dictation
    case reading

    fileprivate var inTheWay: String {
        switch self {
        case .lecture: return "A lecture is being recorded. Stop the recording first."
        case .call: return "You are on a call with Arty. End the call first."
        case .artyBox, .artyBoxVoice: return "ArtyBox is open. Close it first."
        case .dictation: return "Arty is listening. Stop the microphone first."
        case .reading: return "Arty is reading aloud. Wait until it has finished."
        }
    }
}

private func mayRunTogether(_ one: AudioUser, _ other: AudioUser) -> Bool {
    one == other || Set([one, other]) == [.artyBox, .artyBoxVoice]
}

struct AudioUsers {
    private var running: Set<AudioUser> = []

    var needSession: Bool { !running.subtracting([.artyBox]).isEmpty }

    func isRunning(_ user: AudioUser) -> Bool { running.contains(user) }

    mutating func add(_ wanted: AudioUser) -> String? {
        if let blocker = AudioUser.allCases.first(where: { running.contains($0) && !mayRunTogether($0, wanted) }) { return blocker.inTheWay }
        running.insert(wanted)
        return nil
    }

    mutating func remove(_ user: AudioUser) -> Bool { running.remove(user) != nil }
}
