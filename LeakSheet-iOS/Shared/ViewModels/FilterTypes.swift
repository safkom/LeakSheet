import Foundation

// MARK: - Filter pipeline value types

nonisolated struct FilterState: Equatable, Sendable {
    var query: String = ""
    var bestOf = false
    var worstOf = false
    var grails = false
    var recents = false
    var noSnippets = false
    var tabKey: String? = nil
    var narrowed: TrackerSection? = nil
    var stemsLast = false
    var era: String?
    var sort: SongSort?

    var hasBadgeFilter: Bool { bestOf || worstOf || grails }

    var unsorted: FilterState {
        var state = self
        state.era = nil
        state.sort = nil
        return state
    }
}

nonisolated struct FilteredEra: Identifiable, Equatable, Sendable {
    let era: Era
    let sections: [Section]
    let songs: [Song]
    let stats: ArtistViewModel.Stats
    var order: [Int]?

    var id: String { era.name }

    var allSongs: [Song] {
        sections.isEmpty ? songs : sections.flatMap(\.songs)
    }

    var streamableVersions: [SongVersion] {
        let songs = allSongs
        return (order?.map { songs[$0] } ?? songs).flatMap(\.versions).filter(\.isStreamable)
    }

    func sorted(by sort: SongSort) -> FilteredEra {
        var era = self
        era.order = sort.order(of: allSongs, title: \.listedTitle, version: \.bestPlayableVersion)
        return era
    }
}

nonisolated struct MiscEraGroup: Identifiable, Equatable, Sendable {
    let eraName: String
    let entries: [MiscEntry]
    var id: String { eraName }
}

nonisolated struct FilteredContent: Equatable, Sendable {
    let state: FilterState
    var eras: [FilteredEra] = []
    var sortedSongs: [ArtistViewModel.SearchResult] = []
    var searchResults: [ArtistViewModel.SearchResult] = []
    var searchGroups: [SearchGroup] = []
    var recentResults: [ArtistViewModel.RecentResult] = []
    var recentPlaybackItems: [PlaybackListItem] = []
    var recentStreamIndex: [String: Int] = [:]
    var miscResults: [MiscEntry] = []
    var miscEraGroups: [MiscEraGroup] = []

    var section: TrackerSection? {
        state.query.isEmpty ? state.tabKey.map(TrackerSection.tab) ?? .unreleased : state.narrowed
    }

    var page: TrackerPage {
        guard !state.query.isEmpty else {
            if let tabKey = state.tabKey { return .entries(tabKey: tabKey) }
            return state.recents ? .recents : .eras
        }
        switch state.narrowed ?? (searchGroups.count == 1 ? searchGroups[0].section : nil) {
        case nil: return .groups
        case .unreleased: return .songResults
        case .tab(let key): return .entries(tabKey: key)
        }
    }
}

nonisolated enum EraRow: Identifiable, Equatable, Sendable {
    case card(FilteredEra, expanded: Bool)
    case divider(eraName: String)
    case groupHeader(text: String, eraName: String, occurrence: Int)
    case sectionHeader(name: String, eraName: String, group: String?, occurrence: Int, notes: String? = nil)
    case song(Song, eraName: String, eraArt: String?, expanded: Bool, hasMultiple: Bool, isLast: Bool, ordinal: Int)
    case version(SongVersion, index: Int, song: Song, eraName: String, eraArt: String?, isLast: Bool, songOrdinal: Int)
    case eraGap(eraName: String)

    static func cardID(_ eraName: String) -> String { "card::\(eraName)" }

    var id: String {
        switch self {
        case .card(let filtered, _): return Self.cardID(filtered.era.name)
        case .divider(let era): return "div::\(era)"
        case .groupHeader(let text, let era, let nth): return "grp::\(era)::\(text)::\(nth)"
        case .sectionHeader(let name, let era, let group, let nth, _):
            return "sec::\(era)::\(group ?? "")::\(name)::\(nth)"
        case .song(let song, let era, _, _, _, _, let ord): return "song::\(era)::\(ord)::\(song.baseName)"
        case .version(let version, let index, let song, let era, _, _, let songOrd):
            return "ver::\(era)::\(songOrd)::\(song.baseName)::\(version.id)::\(index)"
        case .eraGap(let era): return "gap::\(era)"
        }
    }
}
