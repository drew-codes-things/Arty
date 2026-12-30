import Foundation
import UniformTypeIdentifiers

struct InboxItem: Codable {
    var id = UUID().uuidString
    let type: String
    var name: String?
    var mime: String?
    var text: String?
    var what: String?
    var chat: String?
    var said: String?
    var answer: String?
    var failed: Bool?
    var time: Double?
    var checkIn: Int?
    var due: Double?

    var forPage: [String: Any] {
        let encoded = try? JSONEncoder().encode(self)
        return encoded.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
    }
}

func appFolder(_ name: String) throws -> URL {
    let base = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
    var folder = base.appendingPathComponent(name, isDirectory: true)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    var values = URLResourceValues()
    values.isExcludedFromBackup = true
    try folder.setResourceValues(values)
    return folder
}

final class Inbox {
    private var items: [InboxItem]
    var onAdd: () -> Void = {}

    init() {
        let saved = (try? Self.listFile()).flatMap { try? Data(contentsOf: $0) }
        items = saved.flatMap { try? JSONDecoder().decode([InboxItem].self, from: $0) } ?? []
    }

    private static func listFile() throws -> URL {
        try appFolder("Inbox").appendingPathComponent("list.json")
    }

    static func sharedFile(_ id: String) -> URL? {
        try? appFolder("Inbox").appendingPathComponent(id)
    }

    var forPage: [[String: Any]] { items.map(\.forPage) }

    func add(_ item: InboxItem) {
        items.append(item)
        keep()
        onAdd()
    }

    func remove(_ ids: [String]) {
        for item in items where ids.contains(item.id) && item.type == "file" {
            if let file = Self.sharedFile(item.id) { try? FileManager.default.removeItem(at: file) }
        }
        items.removeAll { ids.contains($0.id) }
        keep()
    }

    func clear() {
        remove(items.map(\.id))
    }

    func addFile(from url: URL) throws {
        let isScoped = url.startAccessingSecurityScopedResource()
        defer { if isScoped { url.stopAccessingSecurityScopedResource() } }
        let type = UTType(filenameExtension: url.pathExtension)?.preferredMIMEType
        let item = InboxItem(type: "file", name: url.lastPathComponent, mime: type ?? "application/octet-stream")
        guard let copy = Self.sharedFile(item.id) else { throw CocoaError(.fileNoSuchFile) }
        try FileManager.default.copyItem(at: url, to: copy)
        if url.path.contains("/Documents/Inbox/") { try? FileManager.default.removeItem(at: url) }
        add(item)
    }

    private func keep() {
        do {
            try JSONEncoder().encode(items).write(to: Self.listFile(), options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        } catch {
            NSLog("Arty could not keep its inbox: %@", error.localizedDescription)
        }
    }
}
