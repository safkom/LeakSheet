import Foundation

nonisolated enum SongFilter: String, CaseIterable, Sendable {
    case all, bestOf, recent, recentBest

    static let storageKey = "songFilter"

    static func remembered(in defaults: UserDefaults = .standard) -> SongFilter {
        defaults.string(forKey: storageKey).flatMap(SongFilter.init(rawValue:)) ?? .all
    }

    func remember(in defaults: UserDefaults = .standard) {
        defaults.set(rawValue, forKey: Self.storageKey)
    }
}

extension ArtistViewModel {
    var songFilter: SongFilter? {
        guard !worstOf, !grails else { return nil }
        switch (bestOf, recents) {
        case (false, false): return .all
        case (true, false): return .bestOf
        case (false, true): return .recent
        case (true, true): return .recentBest
        }
    }

    func show(_ filter: SongFilter) {
        guard filter != songFilter else { return }
        bestOf = filter == .bestOf || filter == .recentBest
        recents = filter == .recent || filter == .recentBest
        worstOf = false
        grails = false
        expandedEra = nil
        applyFilters()
    }

    func open(on filter: SongFilter) async {
        show(filter)
        await filterTask?.value
        guard recents ? content.recentResults.isEmpty : content.eras.isEmpty else { return }
        show(.all)
        await filterTask?.value
    }

    func toggleOnlyWorstOf() {
        recents = false
        toggleWorstOf()
    }

    func toggleOnlyGrails() {
        recents = false
        toggleGrails()
    }
}
