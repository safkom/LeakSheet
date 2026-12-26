import Foundation

extension ArtistViewModel {
    // MARK: - Search across every section

    nonisolated static func searchContent(
        artist: Artist, state: FilterState,
        searchIndex: [[SongSearchFields]], entryIndex: [String: [EntrySearchFields]]
    ) -> FilteredContent {
        var content = FilteredContent(
            state: state, searchResults: computeSearchResults(artist: artist, state: state, searchIndex: searchIndex)
        )
        if !content.searchResults.isEmpty {
            content.searchGroups.append(SearchGroup(
                section: .unreleased, name: "Unreleased", icon: SectionLabel.icon(for: "unreleased"),
                songs: content.searchResults, previewLimit: SearchGroup.songPreviewLimit
            ))
        }
        var matches: [String: [MiscEntry]] = [:]
        for tab in sectionTabs(of: artist, stemsLast: state.stemsLast) {
            if Task.isCancelled { return content }
            let scored = scoredEntries(in: tab, state: state, fields: entryIndex[tab.id])
            guard !scored.isEmpty else { continue }
            matches[tab.id] = scored.map(\.entry)
            let isClosed = state.stemsLast && tab.kind == "stems" && state.tabKey != tab.id
            content.searchGroups.append(SearchGroup(
                section: .tab(tab.id), name: SectionLabel.text(for: tab.name), icon: SectionLabel.icon(for: tab.kind),
                entries: scored.sorted { $0.score > $1.score }.map(\.entry),
                previewLimit: isClosed ? 0 : SearchGroup.entryPreviewLimit
            ))
        }
        if let tabKey = state.tabKey,
           let open = content.searchGroups.firstIndex(where: { $0.section == .tab(tabKey) }) {
            content.searchGroups.insert(content.searchGroups.remove(at: open), at: 0)
        }
        if let sort = state.sort, content.page == .songResults {
            let results = content.searchResults
            content.searchResults = sort
                .order(of: results, title: { $0.song.title(standingFor: $0.version) }, version: \.version)
                .map { results[$0] }
        }
        guard case .entries(let tabKey) = content.page else { return content }
        return content.listing(matches[tabKey] ?? [], eraOrder: artist.eras.map(\.name))
    }

    // MARK: - Entries

    nonisolated struct EntrySearchFields: Sendable {
        let title: String
        let type: String
        let era: String
        let notes: String

        init(entry: MiscEntry) {
            title = Song.nameKey(entry.name)
            type = (entry.entryType ?? "").lowercased()
            era = entry.eraName.lowercased()
            notes = (entry.notes ?? "").lowercased()
        }
    }

    nonisolated static func scoreEntry(fields: EntrySearchFields, needle: String, query: String) -> Int {
        if fields.title == needle { return 100 }
        if fields.title.hasPrefix(needle) { return 70 }
        if fields.title.contains(needle) { return 40 }
        if fields.type.contains(query) || fields.era.contains(query) { return 20 }
        return fields.notes.contains(query) ? 10 : 0
    }

    private nonisolated static func scoredEntries(
        in tab: TabSection, state: FilterState, fields: [EntrySearchFields]?
    ) -> [(entry: MiscEntry, score: Int)] {
        let needle = Song.foldedName(state.query)
        let prepared = fields?.count == tab.entries.count ? fields : nil
        return tab.entries.enumerated().compactMap { index, entry in
            let score = needle.isEmpty
                ? literalScore([entry.name], query: state.query)
                : scoreEntry(
                    fields: prepared?[index] ?? EntrySearchFields(entry: entry), needle: needle, query: state.query
                )
            return score > 0 && entryPassesFilters(entry, state: state) ? (entry, score) : nil
        }
    }

    private nonisolated static func literalScore(_ names: [String], query: String) -> Int {
        let names = names.map { $0.lowercased() }
        if names.contains(query) { return 100 }
        return names.contains { $0.contains(query) } ? 40 : 0
    }

    // MARK: - Songs

    nonisolated struct SearchResult: Identifiable, Hashable, Sendable {
        let song: Song
        let version: SongVersion
        let era: Era
        let score: Int
        let songOrdinal: Int

        var id: String { "search::\(era.name)::\(songOrdinal)::\(song.baseName)::\(version.id)" }
    }

    nonisolated static let maxSearchResults = 500

    private nonisolated static func computeSearchResults(
        artist: Artist, state: FilterState, searchIndex: [[SongSearchFields]]
    ) -> [SearchResult] {
        let needle = Song.foldedName(state.query)
        let useIndex = searchIndex.count == artist.eras.count
        var results: [SearchResult] = []
        for (eraIdx, era) in artist.eras.enumerated() {
            if Task.isCancelled { return [] }
            let songs = era.allSongs
            let eraFields = (useIndex && searchIndex[eraIdx].count == songs.count) ? searchIndex[eraIdx] : nil
            for (songIdx, song) in songs.enumerated() {
                let score = needle.isEmpty
                    ? literalScore(
                        [song.baseName] + song.versions.flatMap { [$0.name] + ($0.altTitles ?? []) }, query: state.query
                    )
                    : scoreSong(fields: eraFields?[songIdx] ?? SongSearchFields(song: song), query: needle)
                guard score > 0 else { continue }
                for version in song.versions where versionPassesFilters(version, state: state) {
                    results.append(SearchResult(
                        song: song, version: version, era: era, score: score, songOrdinal: songIdx
                    ))
                }
            }
        }
        results.sort { $0.score > $1.score }
        return Array(results.prefix(Self.maxSearchResults))
    }
}

extension [ArtistViewModel.SearchResult] {
    nonisolated func playback(
        from id: String, artistName: String, artistSlug: String
    ) -> (items: [PlaybackListItem], start: Int)? {
        let playable = filter(\.version.isStreamable)
        guard let start = playable.firstIndex(where: { $0.id == id }) else { return nil }
        let items = playable.map {
            PlaybackListItem(
                version: $0.version, artistName: artistName, eraName: $0.era.name,
                artUrl: $0.era.artUrl ?? "", artistSlug: artistSlug
            )
        }
        return (items, start)
    }
}
