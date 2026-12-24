import Foundation
import Observation

@Observable
final class HostHealthStore {
    static let shared = HostHealthStore()

    private(set) var downHosts: [String: String] = [:]

    @ObservationIgnored private var lastRefresh: Date?
    @ObservationIgnored private var inFlight: Task<Void, Never>?
    @ObservationIgnored private var generation = 0
    private static let minimumInterval: TimeInterval = 60

    func isDown(link: String?) -> Bool {
        downHost(for: link) != nil
    }

    func downHost(for link: String?) -> String? {
        guard let link, let provider = StreamResolver.provider(for: link) else { return nil }
        return downHosts[provider]
    }

    func refresh(force: Bool = false) async {
        if let inFlight { return await inFlight.value }
        if !force, let lastRefresh, Date().timeIntervalSince(lastRefresh) < Self.minimumInterval { return }
        let started = generation
        let task = Task { await fetch(started) }
        inFlight = task
        await task.value
    }

    private func fetch(_ started: Int) async {
        let hosts = try? await APIClient.shared.fetchHostHealth()
        guard started == generation else { return }
        inFlight = nil
        guard let hosts else { return }
        downHosts = Self.downHosts(from: hosts)
        lastRefresh = Date()
    }

    func reset() {
        generation += 1
        inFlight = nil
        downHosts = [:]
        lastRefresh = nil
    }

    nonisolated static func downHosts(from hosts: [HostStatus]) -> [String: String] {
        Dictionary(hosts.filter(\.isDown).map { ($0.provider, $0.host) }, uniquingKeysWith: { first, _ in first })
    }
}
