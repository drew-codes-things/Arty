import AppIntents

struct TalkToArtyIntent: AppIntent {
    static var title: LocalizedStringResource = "Talk to Arty"
    static var description = IntentDescription("Opens Arty and listens for one message.")
    static var openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        AppParts.shared.inbox.add(InboxItem(type: "open", what: "talk"))
        return .result()
    }
}

struct CallArtyIntent: AppIntent {
    static var title: LocalizedStringResource = "Call Arty"
    static var description = IntentDescription("Opens Arty and starts a call.")
    static var openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        AppParts.shared.inbox.add(InboxItem(type: "open", what: "call"))
        return .result()
    }
}

struct SendTextToArtyIntent: AppIntent {
    static var title: LocalizedStringResource = "Send text to Arty"
    static var description = IntentDescription("Puts text or a link in Arty's message box. Nothing is sent until you tap Send.")
    static var openAppWhenRun = true

    @Parameter(title: "Text")
    var text: String

    @MainActor
    func perform() async throws -> some IntentResult {
        AppParts.shared.inbox.add(InboxItem(type: "text", text: text))
        return .result()
    }
}

struct ArtyShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(intent: TalkToArtyIntent(), phrases: ["Talk to \(.applicationName)"])
        AppShortcut(intent: CallArtyIntent(), phrases: ["Call \(.applicationName)"])
    }
}
