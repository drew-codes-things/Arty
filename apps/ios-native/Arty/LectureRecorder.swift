import AVFoundation
import UIKit

private let sampleRate = 16_000.0
private let bitRate = 32_000
private let bitsPerByte = 8
private let audioType = "audio/aac"
private let audioExtension = "aac"
private let uploadTimeout: TimeInterval = 900
private let checkPause: TimeInterval = 2

private struct LectureNote: Codable {
    let title: String
}

final class LectureRecorder: NSObject, AVAudioRecorderDelegate {
    private var recorder: AVAudioRecorder?
    private var state = LectureState()
    private var check: Timer?
    private var observers: [NSObjectProtocol] = []
    var onChange: ([String: Any]) -> Void = { _ in }

    override init() {
        super.init()
        let centre = NotificationCenter.default
        observers = [
            centre.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
                let kind = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                self?.take(kind == AVAudioSession.InterruptionType.began.rawValue ? .interrupted : .interruptionOver)
            },
            centre.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in self?.take(.broke) },
            centre.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in self?.take(.cameBack) },
        ]
    }

    private var isRecording: Bool { recorder != nil }

    var forPage: [String: Any] {
        ["recording": isRecording, "paused": state.phase == .paused, "saved": saved()]
    }

    private func take(_ event: LectureEvent) {
        switch state.take(event) {
        case .none: break
        case .goOn: take(goOn() ? .wentOn : .couldNotGoOn)
        case .tell: onChange(forPage)
        case .keep:
            close()
            onChange(forPage.merging(["problem": lectureStoppedWords]) { $1 })
        }
    }

    func start(title: String, _ done: @escaping (String?) -> Void) {
        if isRecording { return done(nil) }
        AVAudioSession.sharedInstance().requestRecordPermission { allowed in
            DispatchQueue.main.async {
                guard allowed else { return done("Arty needs the microphone. Allow it in the Settings app, under Arty.") }
                done(self.begin(title))
            }
        }
    }

    private func begin(_ title: String) -> String? {
        if isRecording { return nil }
        do {
            try AudioOwner.shared.begin(.lecture)
        } catch {
            return words(for: error)
        }
        let id = UUID().uuidString
        do {
            recorder = try startedRecorder(id, title)
        } catch {
            AudioOwner.shared.end(.lecture)
            try? delete(id)
            return words(for: error)
        }
        _ = state.take(.started)
        check = Timer.scheduledTimer(withTimeInterval: checkPause, repeats: true) { [weak self] _ in
            self?.take(.checked(isRunning: self?.recorder?.isRecording == true))
        }
        return nil
    }

    private func startedRecorder(_ id: String, _ title: String) throws -> AVAudioRecorder {
        let audio = try audioFile(id)
        let name = title.isEmpty ? "Lecture \(Date().formatted(date: .abbreviated, time: .shortened))" : title
        let made = try AVAudioRecorder(url: audio, settings: [
            AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: sampleRate, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: bitRate,
        ])
        guard made.record() else { throw SetupProblem(message: ListenFailure.noMicrophone.words) }
        made.delegate = self
        try JSONEncoder().encode(LectureNote(title: name)).write(to: noteFile(audio), options: .completeFileProtectionUntilFirstUserAuthentication)
        return made
    }

    private func goOn() -> Bool {
        guard let recorder, recorder.currentTime > 0 else { return false }
        do {
            try AudioOwner.shared.begin(.lecture)
        } catch {
            return false
        }
        return recorder.record()
    }

    func stop() {
        _ = state.take(.stopped)
        close()
    }

    private func close() {
        check?.invalidate()
        check = nil
        let ended = recorder
        recorder = nil
        ended?.stop()
        AudioOwner.shared.end(.lecture)
    }

    private func brokeOff(_ ended: AVAudioRecorder) {
        DispatchQueue.main.async {
            if ended === self.recorder { self.take(.broke) }
        }
    }

    func audioRecorderDidFinishRecording(_ recorder: AVAudioRecorder, successfully flag: Bool) {
        brokeOff(recorder)
    }

    func audioRecorderEncodeErrorDidOccur(_ recorder: AVAudioRecorder, error: Error?) {
        brokeOff(recorder)
    }

    private func audioFile(_ id: String) throws -> URL {
        guard UUID(uuidString: id) != nil else { throw CocoaError(.fileNoSuchFile) }
        return try appFolder("Lectures").appendingPathComponent(id).appendingPathExtension(audioExtension)
    }

    private func noteFile(_ audio: URL) -> URL {
        audio.deletingPathExtension().appendingPathExtension("json")
    }

    private func title(_ audio: URL) -> String {
        let note = (try? Data(contentsOf: noteFile(audio))).flatMap { try? JSONDecoder().decode(LectureNote.self, from: $0) }
        return note?.title ?? "Lecture"
    }

    private func saved() -> [[String: Any]] {
        let files = (try? appFolder("Lectures")).flatMap { try? FileManager.default.contentsOfDirectory(at: $0, includingPropertiesForKeys: [.fileSizeKey]) } ?? []
        return files.filter { $0.pathExtension == audioExtension && $0 != recorder?.url }.map { file in
            let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            return ["id": file.deletingPathExtension().lastPathComponent, "title": title(file), "seconds": size * bitsPerByte / bitRate]
        }
    }

    func send(_ id: String, with client: ServerClient) async throws {
        let file = try audioFile(id)
        let name = title(file)
        let headers = ["Content-Type": audioType, "X-Filename": "lecture-\(id).\(audioExtension)"]
        let uploaded = try await client.ask("POST", "/v1/files", headers: headers, file: file, timeout: uploadTimeout)
        guard let fileId = uploaded["id"] as? String else { throw SetupProblem(message: "Arty didn't take the recording. It is still on this iPhone.") }
        _ = try await client.ask("POST", "/v1/lectures", json: ["file_id": fileId, "title": name])
        try delete(id)
    }

    func delete(_ id: String) throws {
        let file = try audioFile(id)
        try FileManager.default.removeItem(at: file)
        try? FileManager.default.removeItem(at: noteFile(file))
    }

    func forgetAll() {
        stop()
        do {
            try FileManager.default.removeItem(at: appFolder("Lectures"))
        } catch {
            NSLog("Arty could not delete its recordings: %@", error.localizedDescription)
        }
    }
}
