import Foundation
import UIKit

private let linkTimeout: TimeInterval = 30

private struct LinkRoute {
    let origins: [String]

    func post(_ path: String, _ body: [String: Any]) async throws -> (answer: [String: Any], route: LinkRoute) {
        var lastFailure: Error = PhoneLinkError.wrongShape
        for origin in origins {
            let client = ServerClient(connection: Connection(origin: origin, credentials: Credentials(key: "", accessId: "", accessSecret: "")))
            defer { client.close() }
            do {
                let answer = try await client.ask("POST", path, json: body, keyUse: .open, timeout: linkTimeout)
                return (answer, LinkRoute(origins: [origin]))
            } catch let refusal as ServerAnswerError where refusal.isFromArty {
                throw refusal
            } catch {
                lastFailure = error
            }
        }
        throw lastFailure
    }
}

func linkPhone(target: ServerTarget, offer: LinkOffer) async throws -> Connection {
    let name = await MainActor.run { UIDevice.current.name }
    let home = try? parseServerAddress(offer.homeAddress).get()
    let route = LinkRoute(origins: [target.origin] + [home?.origin].compactMap { $0 }.filter { $0 != target.origin })
    let link = await Task.detached { PhoneLink(offer: offer) }.value
    let begun = try await route.post(PhoneLink.beginPath, link.beginBody(name: name))
    let key = try await Task.detached { try link.agreedKey(begun: begun.answer) }.value
    let finished = try await begun.route.post(PhoneLink.finishPath, link.finishBody(begun: begun.answer, key: key))
    return Connection(origin: target.origin, credentials: try link.credentials(finished: finished.answer, key: key))
}

func words(for error: Error) -> String {
    switch error {
    case let known as PhoneLinkError: return known.message
    case let known as ServerFailure: return known.message
    case let known as SetupProblem: return known.message
    default: return error.localizedDescription
    }
}
