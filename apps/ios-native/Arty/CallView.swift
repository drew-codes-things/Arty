import SwiftUI

private extension CallPhase {
    var label: String {
        switch self {
        case .listening: return "Listening"
        case .thinking: return "Thinking"
        case .speaking: return "Speaking. Talk or tap to interrupt"
        case .muted: return "Muted"
        }
    }

    var colour: Color {
        switch self {
        case .listening, .speaking: return .accentColor
        case .thinking: return .orange
        case .muted: return .gray
        }
    }
}

struct CallView: View {
    @ObservedObject var call: CallController

    var body: some View {
        VStack(spacing: 28) {
            Spacer()
            Button(action: call.interrupt) {
                Circle().fill(call.state.phase.colour).frame(width: 160, height: 160)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(call.state.phase == .speaking ? "Interrupt Arty" : call.state.phase.label)
            phaseLabel
            Text(call.state.phase == .speaking ? call.lastReply : call.heard).multilineTextAlignment(.center).lineLimit(6)
            if let problem = call.problem { Text(problem).foregroundColor(.red).multilineTextAlignment(.center) }
            Spacer()
            HStack(spacing: 40) {
                Button(action: call.toggleMute) {
                    Label(call.state.isMuted ? "Unmute" : "Mute", systemImage: call.state.isMuted ? "mic.slash.fill" : "mic.fill")
                }
                Button(role: .destructive, action: call.end) { Label("End", systemImage: "phone.down.fill") }
            }
            .buttonStyle(.bordered)
            .controlSize(.large)
        }
        .padding(24)
    }

    @ViewBuilder private var phaseLabel: some View {
        if let askedAt = call.askedAt {
            TimelineView(.periodic(from: askedAt, by: 1)) { moment in
                Text("Thinking... \(max(0, Int(moment.date.timeIntervalSince(askedAt))))s")
            }
        } else {
            Text(call.state.phase.label)
        }
    }
}
