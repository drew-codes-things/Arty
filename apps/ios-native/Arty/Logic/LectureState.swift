import Foundation

let lectureStoppedWords = "The lecture recording stopped by itself. What was recorded is kept under More, Lectures."
private let silentChecksBeforeGivingUp = 2

enum LecturePhase: Equatable {
    case idle
    case recording
    case paused
}

enum LectureEvent: Equatable {
    case started
    case stopped
    case interrupted
    case interruptionOver
    case cameBack
    case wentOn
    case couldNotGoOn
    case checked(isRunning: Bool)
    case broke
}

enum LectureStep: Equatable {
    case none
    case goOn
    case tell
    case keep
}

struct LectureState {
    private(set) var phase = LecturePhase.idle
    private var isInterruptionOver = false
    private var silentChecks = 0

    mutating func take(_ event: LectureEvent) -> LectureStep {
        switch event {
        case .started:
            self = LectureState()
            phase = .recording
            return .none
        case .stopped:
            phase = .idle
            return .none
        default: return phase == .idle ? .none : takeWhileOn(event)
        }
    }

    private mutating func takeWhileOn(_ event: LectureEvent) -> LectureStep {
        switch event {
        case .interrupted:
            isInterruptionOver = false
            return change(to: .paused)
        case .interruptionOver:
            isInterruptionOver = true
            return .goOn
        case .cameBack: return phase == .paused ? .goOn : .none
        case .wentOn: return change(to: .recording)
        case .couldNotGoOn: return isInterruptionOver ? end() : .none
        case .checked(let isRunning): return check(isRunning)
        case .broke: return end()
        case .started, .stopped: return .none
        }
    }

    private mutating func change(to next: LecturePhase) -> LectureStep {
        if phase == next { return .none }
        phase = next
        silentChecks = 0
        return .tell
    }

    private mutating func check(_ isRunning: Bool) -> LectureStep {
        silentChecks = isRunning || phase == .paused ? 0 : silentChecks + 1
        return silentChecks < silentChecksBeforeGivingUp ? .none : end()
    }

    private mutating func end() -> LectureStep {
        phase = .idle
        return .keep
    }
}
