import Foundation
import Observation

@Observable
final class HostHealthStore {
    static let shared = HostHealthStore()

    private(set) var downHosts: [String: String] = [:]

    @ObservationIgnored private var lastRefresh: Date?
    @ObservationIgnored private var refreshing = false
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
        guard !refreshing else { return }
        if !force, let lastRefresh, Date().timeIntervalSince(lastRefresh) < Self.minimumInterval { return }
        refreshing = true
        defer { refreshing = false }
        let started = generation
        guard let hosts = try? await APIClient.shared.fetchHostHealth() else { return }
        guard started == generation else { return }
        downHosts = Self.downHosts(from: hosts)
        lastRefresh = Date()
    }

    func reset() {
        generation += 1
        refreshing = false
        downHosts = [:]
        lastRefresh = nil
    }

    nonisolated static func downHosts(from hosts: [HostStatus]) -> [String: String] {
        Dictionary(hosts.filter(\.isDown).map { ($0.provider, $0.host) }, uniquingKeysWith: { first, _ in first })
    }
}
