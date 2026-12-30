import Foundation

private let approvalKind = "approval"
private let answeredKind = "answered"
private let checkInKind = "check_in"
private let pastDuePhase = "past_due"
private let knownCategories: Set<String> = ["email", "server", "tasks", "approvals", "reminders", "calendar", "lectures", "arty", "other"]
private let categoryOfOldKind = ["approval": "approvals", "reminder": "reminders", "alert": "server"]
private let previewCharacters = 60
private let phoneActionPattern = "\\s*<phone-action>[\\s\\S]*?</phone-action>\\s*"

struct Announcement: Equatable {
    let id: Int
    let kind: String
    let category: String
    let title: String
    let message: String
    let taskId: Int?
    let checkIn: Int?

    init?(_ object: [String: Any]) {
        guard let id = object["id"] as? Int else { return nil }
        let kind = object["kind"] as? String ?? ""
        let named = (object["category"] as? String ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        self.id = id
        self.kind = kind
        category = knownCategories.contains(named) ? named : categoryOfOldKind[kind] ?? "other"
        title = object["title"] as? String ?? ""
        message = object["message"] as? String ?? ""
        taskId = object["task_id"] as? Int
        checkIn = object["check_in"] as? Int
    }

    var hidesTextWhenLocked: Bool { kind == approvalKind || taskId != nil }
    var asksForAnswer: Bool { kind == approvalKind && taskId != nil }
    var isCheckIn: Bool { kind == checkInKind }
    var closesQuestion: Bool { kind == answeredKind && taskId != nil }
}

struct NoticeText: Equatable {
    let title: String
    let body: String

    static let hidden = NoticeText(title: "Arty needs your answer", body: "Unlock your iPhone to see what Arty is asking.")
}

func noticeText(for item: Announcement) -> NoticeText {
    item.hidesTextWhenLocked ? .hidden : NoticeText(title: item.title.isEmpty ? "Arty" : item.title, body: item.message)
}

struct WaitingCheckIn: Equatable {
    let id: Int
    let due: Double
    let title: String
    let isPastDue: Bool
}

struct CheckInNotice: Equatable {
    let text: NoticeText
    let entry: WaitingCheckIn?
    let isSilent: Bool
}

func readWaitingCheckIns(_ answer: [String: Any]) -> [WaitingCheckIn] {
    (answer["waiting"] as? [[String: Any]] ?? []).compactMap { entry in
        guard let id = entry["id"] as? Int, let due = entry["due"] as? Double, let title = entry["title"] as? String else { return nil }
        return WaitingCheckIn(id: id, due: due, title: title, isPastDue: entry["phase"] as? String == pastDuePhase)
    }
}

func checkInNotice(for item: Announcement, waiting: [WaitingCheckIn]?) -> CheckInNotice? {
    let asAnnounced = noticeText(for: item)
    guard let waiting else { return CheckInNotice(text: asAnnounced, entry: nil, isSilent: false) }
    guard let id = item.checkIn else { return waiting.isEmpty ? nil : CheckInNotice(text: asAnnounced, entry: nil, isSilent: true) }
    guard let entry = waiting.first(where: { $0.id == id }) else { return nil }
    return CheckInNotice(text: NoticeText(title: entry.title, body: item.message), entry: entry, isSilent: entry.isPastDue)
}

struct NewsCheck: Equatable {
    let last: Int
    let toShow: [Announcement]
    let answeredTasks: [Int]
}

func readNews(_ answer: [String: Any], known last: Int?, quiet: Set<String>) -> NewsCheck {
    let items = (answer["announcements"] as? [[String: Any]] ?? []).compactMap(Announcement.init)
    let newest = max(answer["last"] as? Int ?? 0, last ?? 0)
    guard let last else { return NewsCheck(last: newest, toShow: [], answeredTasks: []) }
    let fresh = items.filter { $0.id > last }
    let answered = fresh.filter(\.closesQuestion).compactMap(\.taskId)
    let toShow = fresh.filter { item in
        let isSettled = item.asksForAnswer && item.taskId.map(answered.contains) == true
        return !item.closesQuestion && !quiet.contains(item.category) && !isSettled
    }
    return NewsCheck(last: newest, toShow: toShow, answeredTasks: answered)
}

func withoutPhoneAction(_ reply: String) -> String {
    reply.replacingOccurrences(of: phoneActionPattern, with: "\n", options: .regularExpression).trimmingCharacters(in: .whitespacesAndNewlines)
}

func replyPreview(_ reply: String) -> String {
    let line = withoutPhoneAction(reply).split(whereSeparator: \.isWhitespace).joined(separator: " ")
    return line.count <= previewCharacters ? line : line.prefix(previewCharacters - 1).trimmingCharacters(in: .whitespaces) + "\u{2026}"
}
