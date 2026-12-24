import AVFoundation

private let voiceLanguage = "en-GB"

final class Speaker: NSObject, AVSpeechSynthesizerDelegate {
    private let synthesizer = AVSpeechSynthesizer()
    private var waiting: Set<ObjectIdentifier> = []
    var onSilent: () -> Void = {}

    override init() {
        super.init()
        synthesizer.delegate = self
    }

    var isSpeaking: Bool { !waiting.isEmpty }

    func say(_ text: String) {
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = AVSpeechSynthesisVoice(language: voiceLanguage)
        waiting.insert(ObjectIdentifier(utterance))
        synthesizer.speak(utterance)
    }

    func stop() {
        waiting.removeAll()
        synthesizer.stopSpeaking(at: .immediate)
    }

    private func ended(_ utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        DispatchQueue.main.async {
            guard self.waiting.remove(id) != nil, self.waiting.isEmpty else { return }
            self.onSilent()
        }
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        ended(utterance)
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        ended(utterance)
    }
}
