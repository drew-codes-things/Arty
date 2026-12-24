import SwiftUI

enum Sheet: Identifiable {
    case settings
    case share(URL)

    var id: String {
        switch self {
        case .settings: return "settings"
        case .share(let file): return file.path
        }
    }
}

final class Screen: ObservableObject {
    @Published var sheet: Sheet?
    @Published var isArtyBoxOpen = false
}

final class AppParts {
    static let shared = AppParts()

    let store = ServerStore()
    let inbox = Inbox()
    let screen = Screen()
    let lectures = LectureRecorder()
    let speaker = Speaker()
    let call: CallController
    let notifier: Notifier

    private init() {
        call = CallController(inbox: inbox, store: store)
        notifier = Notifier(store: store, inbox: inbox)
        speaker.onSilent = { AudioOwner.shared.end(.reading) }
        store.onChange = { [call, notifier] in
            call.end()
            notifier.forget()
        }
    }

    func stopReading() {
        speaker.stop()
        AudioOwner.shared.end(.reading)
    }

    func forget(everything: Bool) {
        if everything {
            call.dropAnswers()
            lectures.forgetAll()
            inbox.clear()
            store.forgetEverything()
        } else {
            store.forgetKeys()
        }
    }

    func open(_ url: URL) {
        guard url.isFileURL else { return }
        do {
            try inbox.addFile(from: url)
        } catch {
            NSLog("Arty could not take a shared file: %@", error.localizedDescription)
        }
    }
}
