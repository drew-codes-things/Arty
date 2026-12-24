import Foundation

private let approvalKind = "approval"
private let answeredKind = "answered"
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
    }

    var hidesTextWhenLocked: Bool { kind == approvalKind || taskId != nil }
    var asksForAnswer: Bool { kind == approvalKind && taskId != nil }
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
