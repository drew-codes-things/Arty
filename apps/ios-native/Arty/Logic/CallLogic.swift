import Foundation

private let newWordsForTalkOver = 2
private let stoppingWords: Set<String> = ["stop", "wait", "arty", "quiet", "no"]
private let keptMessages = 14

enum CallPhase: Equatable {
    case listening
    case thinking
    case speaking
    case muted
}

enum CallStep: Equatable {
    case none
    case show(String)
    case send(String)
    case stopSpeaking
}

func wordsOf(_ text: String) -> [String] {
    text.lowercased().replacingOccurrences(of: "'", with: "").components(separatedBy: CharacterSet.alphanumerics.inverted).filter { !$0.isEmpty }
}

func isTalkOver(heard: String, spoken: String) -> Bool {
    let said = Set(wordsOf(spoken))
    let new = wordsOf(heard).filter { !said.contains($0) }
    return new.count >= newWordsForTalkOver || new.contains(where: stoppingWords.contains)
}

func withoutEcho(heard: String, spoken: String) -> String {
    let said = Set(wordsOf(spoken))
    let kept = heard.split(separator: " ").drop { piece in
        let words = wordsOf(String(piece))
        return words.allSatisfy(said.contains)
    }
    return kept.joined(separator: " ")
}

struct CallState {
    private(set) var phase: CallPhase = .listening
    private(set) var isMuted = false
    private var spoken = ""
    private var wasTalkedOver = false

    mutating func hear(_ text: String, isWhole: Bool) -> CallStep {
        if isMuted || phase == .thinking { return .none }
        if phase == .speaking {
            guard isTalkOver(heard: text, spoken: spoken) else { return .none }
            wasTalkedOver = true
            phase = .listening
            return .stopSpeaking
        }
        let own = wasTalkedOver ? withoutEcho(heard: text, spoken: spoken) : text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isWhole else { return .show(own) }
        wasTalkedOver = false
        if own.isEmpty { return .none }
        phase = .thinking
        spoken = ""
        return .send(own)
    }

    mutating func speak(_ text: String) {
        spoken += (spoken.isEmpty ? "" : " ") + text
        phase = .speaking
    }

    mutating func speakWhileThinking(_ text: String) {
        spoken += (spoken.isEmpty ? "" : " ") + text
    }

    mutating func finishedTurn() {
        phase = isMuted ? .muted : .listening
    }

    mutating func interrupt() -> CallStep {
        guard phase == .speaking else { return .none }
        finishedTurn()
        return .stopSpeaking
    }

    mutating func setMuted(_ muted: Bool) {
        isMuted = muted
        if phase == .listening || phase == .muted { finishedTurn() }
    }
}

struct BusyLine: Equatable {
    let id: Int
    let text: String
}

struct SpokenAnswer {
    private var said = ""
    private var lastBusyLine = 0

    mutating func newBusyLine(_ line: BusyLine?) -> String? {
        guard let line, said.isEmpty, line.id > lastBusyLine else { return nil }
        lastBusyLine = line.id
        return line.text
    }

    mutating func newWords(in speech: String) -> String? {
        if speech.isEmpty { return nil }
        let isLonger = speech.hasPrefix(said)
        let rest = (isLonger ? String(speech.dropFirst(said.count)) : speech).trimmingCharacters(in: .whitespacesAndNewlines)
        said = speech
        return rest.isEmpty ? nil : rest
    }
}

func callReport(isInCall: Bool) -> [String: Any] {
    ["app": "iphone", "calls": false, "in_call": isInCall]
}

struct CallTalk {
    let chat: String
    private let base: [String: Any]
    private let instructions: [[String: Any]]
    private var messages: [[String: Any]]

    init?(chat: String, body: [String: Any]) {
        guard !chat.isEmpty, let all = body["messages"] as? [[String: Any]], body["model"] is String else { return nil }
        self.chat = chat
        base = body
        instructions = all.filter { $0["role"] as? String == "system" }
        messages = all.filter { $0["role"] as? String != "system" }
    }

    func body(asking said: String, turnId: String, at now: Date) -> [String: Any] {
        let asked: [String: Any] = ["role": "user", "content": said, "time": Int(now.timeIntervalSince1970)]
        var recent = Array(messages.suffix(keptMessages - 1))
        while recent.count < messages.count, let first = recent.first, first["role"] as? String != "user" { recent.removeFirst() }
        var made = base
        made["messages"] = instructions + recent + [asked]
        made["turn_id"] = turnId
        return made
    }

    mutating func keep(said: String, answer: String) {
        messages.append(["role": "user", "content": said])
        messages.append(["role": "assistant", "content": answer])
    }
}

enum JobState: Equatable {
    case running(speech: String, busyLine: BusyLine? = nil)
    case done(answer: String, speech: String)
    case failed(String)
}

private func busyLine(of job: [String: Any]) -> BusyLine? {
    let hasBegun = !(job["speech"] as? String ?? "").isEmpty || !(job["partial"] as? String ?? "").isEmpty
    guard !hasBegun, let line = job["busy_line"] as? [String: Any], let id = line["id"] as? Int, let text = line["text"] as? String else { return nil }
    return BusyLine(id: id, text: text)
}

func readJob(_ job: [String: Any]) -> JobState {
    let speech = job["speech"] as? String ?? ""
    switch job["status"] as? String {
    case "running": return .running(speech: speech, busyLine: busyLine(of: job))
    case "done":
        let answer = job["answer"] as? String ?? ""
        return .done(answer: answer, speech: speech.isEmpty ? withoutPhoneAction(answer) : speech)
    default: return .failed("Arty hit an error: \(job["error"] as? String ?? "no reason given")")
    }
}
