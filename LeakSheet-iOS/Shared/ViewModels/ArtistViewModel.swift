import Foundation
import SwiftUI
import Observation

@MainActor
@Observable
final class ArtistViewModel {
    // MARK: - Input

    let artist: Artist

    let artistStats: Stats
    let eraStatsByName: [String: Stats]
    private let tabStatsByKey: [String: Stats]

    var visibleStats: Stats { shownTabStats ?? artistStats }

    private var shownTabStats: Stats? {
        guard case .entries(let key) = content.page else { return nil }
        return tabStatsByKey[key]
    }

    var shownCount: Int {
        switch content.page {
        case .entries: return content.miscResults.count
        case .groups: return content.searchGroups.reduce(0) { $0 + $1.count }
        case .songResults: return content.searchResults.count
        case .recents: return content.recentResults.count
        case .eras:
            if content.state == FilterState() { return artistStats.total }
            return content.eras.reduce(0) { total, era in
                total + era.allSongs.reduce(0) { $0 + $1.versions.count }
            }
        }
    }

    var shownCountLabel: String {
        switch content.page {
        case .entries: return [shownTabName, Format.entries(shownCount)].compactMap { $0 }.joined(separator: " · ")
        case .groups: return countLabel("result")
        case .eras, .recents, .songResults: return countLabel("track")
        }
    }

    func countLabel(_ unit: String) -> String {
        content.searchResults.count == Self.maxSearchResults
            ? "\(shownCount.formatted())+ \(unit)s" : Format.count(shownCount, unit)
    }

    var shownTabName: String? {
        guard case .entries(let key) = content.page else { return nil }
        return availableTabs.first { $0.id == key }.map { SectionLabel.text(for: $0.name) }
    }

    var isShowingTabEntries: Bool { shownTabStats != nil }

    // MARK: - Search

    var loadNotice: String?

    var searchQuery: String = "" {
        didSet { scheduleDebounce() }
    }
    var debouncedQuery: String = "" {
        didSet { if debouncedQuery.isEmpty != oldValue.isEmpty { songSort = nil } }
    }
    var debounceTask: Task<Void, Never>?

    // MARK: - Filters

    var bestOf: Bool = false
    var worstOf: Bool = false
    var grails: Bool = false
    var recents: Bool = false {
        didSet { if recents != oldValue { songSort = nil } }
    }
    var noSnippets: Bool = false

    var isBadgeFilterActive: Bool { bestOf || worstOf || grails }
    var selectedTabKey: String? {
        didSet { if selectedTabKey != oldValue { songSort = nil } }
    }
    var narrowed: TrackerSection? {
        didSet { if narrowed != oldValue { songSort = nil } }
    }
    var expandedEra: String? {
        didSet { if expandedEra != oldValue { songSort = nil } }
    }
    var songSort: SongSort?
    var filtersStayInEra = false
    var expandedSongs: Set<String> = []

    // MARK: - Pipeline output

    var content: FilteredContent
    var isFiltering = false
    var filterTask: Task<Void, Never>?

    var eraRows: [EraRow] = []

    var colorScheme: ColorScheme = .dark

    let songKeyEras: [String: [CrossEraRef]]
    let evolutionSongs: [Int: [CrossEraRef]]
    let evolutionEntries: [Int: [RelatedGroup]]
    let tabEntries: [MiscEntry.ID: TabEntry]
    let baseNameEras: [String: [CrossEraRef]]
    let versionOwners: [String: String]
    let titleKeySongs: [String: [CrossEraRef]]
    let altTitleKeySongs: [String: [CrossEraRef]]
    let eraOrder: [String: Int]
    let creditIndex: [CreditRole: [String: [CreditHit]]]
    let creditDisplayNames: [String: String]

    let searchIndex: [[SongSearchFields]]
    let entryIndex: [String: [EntrySearchFields]]
    let allEraPlaybackContexts: [EraSongContext]
    var eraPlaybackContexts: [EraSongContext]
    var eraPlaybackRevision = 0
    var eraPlaybackIsFiltered = false

    // MARK: - Recents windowing

    var visibleRecents: [RecentResult] = []
    static let recentsPageSize = 60

    // MARK: - Era display colors

    var eraDisplay: [String: EraDisplayColors] = [:]
    var pendingEraColors: [String: EraDisplayColors] = [:]
    var eraColorFlushScheduled = false

    var isSearching: Bool { !debouncedQuery.isEmpty }
    var hasSearchText: Bool { !trimmedSearchText.isEmpty }
    var trimmedSearchText: String { searchQuery.trimmingCharacters(in: .whitespaces) }

    var availableTabs: [TabSection] {
        Self.sectionTabs(of: artist, stemsLast: false)
    }

    // MARK: - Init

    convenience init(artist: Artist) {
        self.init(artist: artist, precomputed: Precomputed(artist: artist))
    }

    init(artist: Artist, precomputed: Precomputed) {
        self.artist = artist
        self.eraStatsByName = precomputed.eraStatsByName
        self.tabStatsByKey = precomputed.tabStatsByKey
        self.artistStats = precomputed.artistStats
        self.content = precomputed.content
        self.songKeyEras = precomputed.songKeyEras
        self.evolutionSongs = precomputed.evolutionSongs
        self.evolutionEntries = precomputed.evolutionEntries
        self.tabEntries = precomputed.tabEntries
        self.baseNameEras = precomputed.baseNameEras
        self.versionOwners = precomputed.versionOwners
        self.titleKeySongs = precomputed.titleKeySongs
        self.altTitleKeySongs = precomputed.altTitleKeySongs
        self.eraOrder = precomputed.eraOrder
        self.creditIndex = precomputed.creditIndex
        self.creditDisplayNames = precomputed.creditDisplayNames
        self.searchIndex = precomputed.searchIndex
        self.entryIndex = precomputed.entryIndex
        self.allEraPlaybackContexts = precomputed.eraPlaybackContexts
        self.eraPlaybackContexts = precomputed.eraPlaybackContexts

        let cached = EraColorExtractor.cachedColors()
        for era in artist.eras {
            guard let artUrl = era.artUrl, let color = cached[artUrl] else { continue }
            eraDisplay[era.name] = EraDisplayColors.derive(from: color, in: colorScheme)
        }

        rebuildEraRows()
    }

}
