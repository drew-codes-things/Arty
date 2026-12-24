import BackgroundTasks
import UIKit
import UserNotifications

let refreshTaskName = "arty.refresh"
private let questionCategory = "question"
private let approveAction = "approve"
private let denyAction = "deny"
private let taskIdKey = "task"
private let openKey = "open"
private let tooSoon: TimeInterval = 1
private let earliestRefresh: TimeInterval = 15 * 60
private let watchPause: UInt64 = 3_000_000_000
private let checksPerNews = 5
private let answeredVia = "iphone"

struct WaitingJob: Codable, Equatable {
    let id: String
    let title: String
}

final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    private let defaults: UserDefaults
    private let inbox: Inbox
    private let store: ServerStore
    private var watch: Task<Void, Never>?
    private var extraTime = UIBackgroundTaskIdentifier.invalid

    init(store: ServerStore, inbox: Inbox, defaults: UserDefaults = .standard) {
        self.store = store
        self.inbox = inbox
        self.defaults = defaults
    }

    private var last: Int? {
        get { defaults.object(forKey: "lastAnnouncement") as? Int }
        set { defaults.set(newValue, forKey: "lastAnnouncement") }
    }

    private var quiet: Set<String> {
        get { Set(defaults.stringArray(forKey: "quietCategories") ?? []) }
        set { defaults.set(Array(newValue), forKey: "quietCategories") }
    }

    private var waiting: WaitingJob? {
        get { defaults.data(forKey: "waitingJob").flatMap { try? JSONDecoder().decode(WaitingJob.self, from: $0) } }
        set { defaults.set(newValue.flatMap { try? JSONEncoder().encode($0) }, forKey: "waitingJob") }
    }

    func setUp() {
        let centre = UNUserNotificationCenter.current()
        centre.delegate = self
        let approve = UNNotificationAction(identifier: approveAction, title: "Approve", options: [.authenticationRequired])
        let deny = UNNotificationAction(identifier: denyAction, title: "Deny", options: [.authenticationRequired, .destructive])
        centre.setNotificationCategories([UNNotificationCategory(identifier: questionCategory, actions: [approve, deny], intentIdentifiers: [])])
        let isRegistered = BGTaskScheduler.shared.register(forTaskWithIdentifier: refreshTaskName, using: .main) { [weak self] task in self?.refresh(task) }
        if !isRegistered { NSLog("Arty can't check for news in the background") }
    }

    func askPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
    }

    func forget() {
        stopWatching()
        for key in ["lastAnnouncement", "quietCategories", "waitingJob"] { defaults.removeObject(forKey: key) }
        UNUserNotificationCenter.current().removeAllDeliveredNotifications()
    }

    func pageStands(isHidden: Bool, quiet: [String], waiting: WaitingJob?, lastUpdate: Int) {
        self.quiet = Set(quiet)
        self.waiting = waiting
        if lastUpdate > 0 { last = max(last ?? 0, lastUpdate) }
        if isHidden { startWatching() } else { stopWatching() }
    }

    func appWentAway() {
        let request = BGAppRefreshTaskRequest(identifier: refreshTaskName)
        request.earliestBeginDate = Date(timeIntervalSinceNow: earliestRefresh)
        try? BGTaskScheduler.shared.submit(request)
    }

    private func startWatching() {
        stopWatching()
        extraTime = UIApplication.shared.beginBackgroundTask { [weak self] in self?.endExtraTime() }
        watch = Task { @MainActor [weak self] in
            var round = 0
            while !Task.isCancelled {
                guard let self else { return }
                await self.checkWaitingJob()
                if round % checksPerNews == 0 { await self.checkNews() }
                round += 1
                try? await Task.sleep(nanoseconds: watchPause)
            }
        }
    }

    private func stopWatching() {
        watch?.cancel()
        watch = nil
        endExtraTime()
    }

    private func endExtraTime() {
        guard extraTime != .invalid else { return }
        UIApplication.shared.endBackgroundTask(extraTime)
        extraTime = .invalid
    }

    private func refresh(_ task: BGTask) {
        appWentAway()
        let work = Task { @MainActor in
            await checkWaitingJob()
            await checkNews()
            task.setTaskCompleted(success: !Task.isCancelled)
        }
        task.expirationHandler = { work.cancel() }
    }

    @MainActor
    private func checkWaitingJob() async {
        guard let job = waiting, let client = store.client else { return }
        do {
            let state = readJob(try await client.ask("GET", "/v1/chat/jobs/\(job.id)"))
            guard !Task.isCancelled, waiting == job else { return }
            switch state {
            case .running: return
            case .done(let answer, _): show(id: "reply", NoticeText(title: "Arty has replied", body: replyPreview(answer)), open: "chat")
            case .failed: show(id: "reply", NoticeText(title: "Arty couldn't answer", body: job.title), open: "chat")
            }
            waiting = nil
        } catch let error as ServerAnswerError where lostJobStatuses.contains(error.status) {
            waiting = nil
        } catch {
            return
        }
    }

    @MainActor
    private func checkNews() async {
        guard let client = store.client, let answer = try? await client.ask("GET", "/v1/announcements?after=\(last ?? 0)&wait=0"), !Task.isCancelled else { return }
        let news = readNews(answer, known: last, quiet: quiet)
        last = news.last
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: news.answeredTasks.map { "task-\($0)" })
        for item in news.toShow {
            let id = item.taskId.map { "task-\($0)" } ?? "update-\(item.id)"
            show(id: id, noticeText(for: item), open: "updates", question: item.asksForAnswer ? item.taskId : nil)
        }
    }

    private func show(id: String, _ text: NoticeText, open: String, question: Int? = nil) {
        let content = UNMutableNotificationContent()
        content.title = text.title
        content.body = text.body
        content.sound = .default
        content.userInfo = [openKey: open]
        if let question {
            content.categoryIdentifier = questionCategory
            content.userInfo[taskIdKey] = question
        }
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        let content = response.notification.request.content
        let isAnswer = [approveAction, denyAction].contains(response.actionIdentifier)
        guard isAnswer, let task = content.userInfo[taskIdKey] as? Int else {
            DispatchQueue.main.async {
                if response.actionIdentifier == UNNotificationDefaultActionIdentifier {
                    self.inbox.add(InboxItem(type: "open", what: content.userInfo[openKey] as? String ?? "chat"))
                }
                completionHandler()
            }
            return
        }
        let isTooSoon = Date().timeIntervalSince(response.notification.date) < tooSoon
        Task { @MainActor in
            await self.decide(task, response.actionIdentifier, isTooSoon: isTooSoon)
            completionHandler()
        }
    }

    @MainActor
    private func decide(_ task: Int, _ action: String, isTooSoon: Bool) async {
        if isTooSoon {
            return show(id: "task-\(task)", .hidden, open: "updates", question: task)
        }
        do {
            guard let client = store.client else { throw SetupProblem(message: "This iPhone isn't linked with Arty any more.") }
            _ = try await client.ask("POST", "/v1/tasks/\(task)/\(action)", json: ["message": "", "via": answeredVia])
        } catch {
            show(id: "task-\(task)", NoticeText(title: "Your answer didn't reach Arty", body: words(for: error)), open: "updates", question: task)
        }
    }
}
