import Foundation

nonisolated enum SectionLabel {
    static func icon(for kind: String) -> String {
        switch kind {
        case "unreleased": return "waveform"
        case "misc": return "film.stack"
        case "music_videos": return "video"
        case "released": return "music.note.list"
        case "stems": return "waveform.path"
        default: return "square.grid.2x2"
        }
    }

    static func text(for name: String) -> String {
        let rest = name.unicodeScalars.drop { scalar in
            scalar.properties.isWhitespace || (scalar.value > 0x7F && (
                scalar.properties.isEmoji || scalar.properties.isEmojiModifier
                    || scalar.value == 0xFE0F || scalar.value == 0x200D || scalar.value == 0x20E3))
        }
        let text = String(rest)
        return text.isEmpty ? name : text
    }
}

nonisolated enum TrackerSection: Hashable, Sendable {
    case unreleased
    case tab(String)
}

nonisolated enum TrackerPage: Equatable, Sendable {
    case eras, recents, groups, songResults
    case entries(tabKey: String)
}

nonisolated struct SearchGroup: Identifiable, Equatable, Sendable {
    static let songPreviewLimit = 8
    static let entryPreviewLimit = 3

    let section: TrackerSection
    let name: String
    let icon: String
    var songs: [ArtistViewModel.SearchResult] = []
    var entries: [MiscEntry] = []
    let previewLimit: Int

    var id: String {
        switch section {
        case .unreleased: "group::unreleased"
        case .tab(let key): "group::\(key)"
        }
    }

    var count: Int { songs.count + entries.count }

    enum Item: Equatable, Sendable {
        case song(ArtistViewModel.SearchResult)
        case entry(MiscEntry)

        var eraName: String {
            switch self {
            case .song(let result): result.era.name
            case .entry(let entry): entry.eraName
            }
        }

        var version: SongVersion {
            switch self {
            case .song(let result): result.version
            case .entry(let entry): entry.asSongVersion
            }
        }

        var listID: String {
            switch self {
            case .song(let result): result.id
            case .entry(let entry): entry.id
            }
        }
    }

    struct Row: Identifiable, Equatable, Sendable {
        let id: String
        let item: Item
        let startsEra: Bool
        let endsEra: Bool
    }

    var previewRows: [Row] {
        let items = songs.prefix(previewLimit).map(Item.song) + entries.prefix(previewLimit).map(Item.entry)
        return items.enumerated().map { index, item in
            Row(
                id: "\(id)::\(item.listID)", item: item,
                startsEra: index == 0 || items[index - 1].eraName != item.eraName,
                endsEra: index == items.count - 1 || items[index + 1].eraName != item.eraName
            )
        }
    }
}

extension SearchGroup {
    nonisolated func playback(
        from item: Item, artistName: String, artistSlug: String, eraArt: (String) -> String?
    ) -> (items: [PlaybackListItem], start: Int)? {
        switch item {
        case .song(let result):
            songs.playback(from: result.id, artistName: artistName, artistSlug: artistSlug)
        case .entry(let entry):
            entries.playback(from: entry, artistName: artistName, artistSlug: artistSlug, eraArt: eraArt)
        }
    }
}

extension ArtistViewModel {
    private nonisolated static let badgeTabKinds: Set<String> = [
        "best_of", "worst_of", "special", "grails", "wanted"
    ]

    nonisolated static func sectionTabs(of artist: Artist, stemsLast: Bool) -> [TabSection] {
        let tabs = (artist.tabs ?? []).filter { !badgeTabKinds.contains($0.kind) }
        guard stemsLast else { return tabs }
        return tabs.filter { $0.kind != "stems" } + tabs.filter { $0.kind == "stems" }
    }
}

extension ArtistViewModel {
    var showsSearch: Bool { !content.state.query.isEmpty }

    var offersBadgeFilters: Bool { selectedTabKey == nil || isSearching || worstOf || grails }

    var emptyTabMessage: String {
        let state = content.state
        let badge = state.grails ? "Grails" : state.bestOf ? "Best Of" : state.worstOf ? "Worst Of" : nil
        if showsSearch {
            let isFiltered = state.noSnippets || badge != nil
            return "Nothing on this page matches your search\(isFiltered ? " and filters" : "")."
        }
        if state.noSnippets { return "Hide Snippets is on. Turn it off in Filters to see snippet entries." }
        return badge.map { "No \($0) on this page." } ?? "This page has no entries."
    }

    // MARK: - Choosing a section

    struct SectionItem: Identifiable, Equatable {
        let section: TrackerSection
        let name: String
        let icon: String
        let countLabel: String

        var id: TrackerSection { section }
    }

    #if os(iOS)
    static let putsStemsLast = true
    #else
    static let putsStemsLast = false
    #endif

    var sections: [SectionItem] {
        let tabs = Self.sectionTabs(of: artist, stemsLast: Self.putsStemsLast)
        guard !tabs.isEmpty else { return [] }
        let unreleased = SectionItem(
            section: .unreleased, name: "Unreleased", icon: SectionLabel.icon(for: "unreleased"),
            countLabel: Format.count(artistStats.total, "track")
        )
        return [unreleased] + tabs.map {
            SectionItem(
                section: .tab($0.id), name: SectionLabel.text(for: $0.name), icon: SectionLabel.icon(for: $0.kind),
                countLabel: Format.entries($0.entries.count)
            )
        }
    }

    var currentSection: TrackerSection? {
        hasSearchText ? narrowed : selectedTabKey.map(TrackerSection.tab) ?? .unreleased
    }

    var currentSectionName: String {
        sections.first { $0.section == currentSection }?.name ?? "All results"
    }

    func choose(_ section: TrackerSection) {
        guard section != currentSection else { return }
        if hasSearchText {
            narrowed = section
            applyFilters()
        } else if case .tab(let key) = section {
            selectTab(key)
        } else {
            selectTab(nil)
        }
    }

    func showAllResults() {
        narrowed = nil
        applyFilters()
    }
}
