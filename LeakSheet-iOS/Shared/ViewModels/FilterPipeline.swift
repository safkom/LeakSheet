import Foundation

extension ArtistViewModel {
    // MARK: - Content computation (pure, runs off-main)

    nonisolated static func computeContent(
        artist: Artist,
        state: FilterState,
        eraStats: [String: Stats],
        searchIndex: [[SongSearchFields]] = [],
        entryIndex: [String: [EntrySearchFields]] = [:]
    ) -> FilteredContent {
        if !state.query.isEmpty {
            return searchContent(artist: artist, state: state, searchIndex: searchIndex, entryIndex: entryIndex)
        }
        if let tabKey = state.tabKey {
            let entries = (artist.tabs?.first { $0.id == tabKey }?.entries ?? []).filter {
                entryPassesFilters($0, state: state)
            }
            return FilteredContent(state: state).listing(entries, eraOrder: artist.eras.map(\.name))
        }
        if state.recents {
            return recentContent(artist: artist, state: state)
        }
        let eras = filteredEras(artist: artist, state: state, eraStats: eraStats) ?? []
        guard let sort = state.sort else { return FilteredContent(state: state, eras: eras) }
        if let open = state.era {
            return FilteredContent(state: state, eras: eras.map { $0.era.name == open ? $0.sorted(by: sort) : $0 })
        }
        return FilteredContent(
            state: state, eras: eras, sortedSongs: state.hasBadgeFilter ? sortedSongs(of: eras, by: sort) : []
        )
    }

    private nonisolated static func sortedSongs(of eras: [FilteredEra], by sort: SongSort) -> [SearchResult] {
        let songs = eras.flatMap { filtered in
            filtered.allSongs.enumerated().compactMap { ordinal, song in
                song.bestPlayableVersion.map {
                    SearchResult(song: song, version: $0, era: filtered.era, score: 0, songOrdinal: ordinal)
                }
            }
        }
        return sort.order(of: songs, title: \.song.listedTitle, version: \.version).map { songs[$0] }
    }

    private nonisolated static func recentContent(artist: Artist, state: FilterState) -> FilteredContent {
        let results = computeRecentResults(artist: artist, state: state)
        var playbackItems: [PlaybackListItem] = []
        var streamIndex: [String: Int] = [:]
        for result in results where result.version.isStreamable {
            streamIndex[result.id] = playbackItems.count
            playbackItems.append(PlaybackListItem(
                version: result.version,
                artistName: artist.name,
                eraName: result.era.name,
                artUrl: result.era.artUrl ?? "",
                artistSlug: artist.slug
            ))
        }
        return FilteredContent(
            state: state,
            recentResults: results,
            recentPlaybackItems: playbackItems,
            recentStreamIndex: streamIndex
        )
    }

    private nonisolated static func filteredEras(
        artist: Artist, state: FilterState, eraStats: [String: Stats]
    ) -> [FilteredEra]? {
        var eras: [FilteredEra] = []
        eras.reserveCapacity(artist.eras.count)
        for era in artist.eras {
            if Task.isCancelled { return nil }
            let allSongs = era.allSongs
            guard !allSongs.isEmpty, allSongs.contains(where: { songPassesBadgeFilters(
                $0,
                state: state
            ) }) else { continue }
            let sections = (era.sections ?? []).compactMap { section -> Section? in
                let songs = filterSongs(section.songs, state: state)
                guard !songs.isEmpty else { return nil }
                return Section(name: section.name, group: section.group, songs: songs, notes: section.notes)
            }
            let songs = sections.flatMap(\.songs)
            guard !songs.isEmpty else { continue }
            eras.append(FilteredEra(
                era: era,
                sections: sections,
                songs: songs,
                stats: eraStats[era.name] ?? Stats(total: 0, available: 0, snippets: 0, confirmed: 0, fullHQ: 0)
            ))
        }
        return eras
    }

    private nonisolated static func songPassesBadgeFilters(_ song: Song, state: FilterState) -> Bool {
        (!state.bestOf || song.versions.contains(where: isBestOfVersion))
            && (!state.worstOf || song.versions.contains(where: isWorstOfVersion))
            && (!state.grails || song.versions.contains(where: isGrailOrWantedVersion))
    }

    nonisolated static func versionPassesFilters(_ version: SongVersion, state: FilterState) -> Bool {
        (!state.bestOf || isBestOfVersion(version))
            && (!state.worstOf || isWorstOfVersion(version))
            && (!state.grails || isGrailOrWantedVersion(version))
            && !(state.noSnippets && shouldFilterForNoSnippets(version))
    }

    private nonisolated static func filterSongs(_ songs: [Song], state: FilterState) -> [Song] {
        guard state.bestOf || state.worstOf || state.grails || state.noSnippets else { return songs }
        return songs.compactMap { song in
            song.withFilteredVersions { version in
                versionPassesFilters(version, state: state)
            }
        }
    }

    // MARK: - Recents

    nonisolated struct RecentResult: Identifiable, Equatable, Sendable {
        let song: Song
        let version: SongVersion
        let era: Era
        let timestamp: TimeInterval
        let songOrdinal: Int

        var id: String { "recent::\(era.name)::\(songOrdinal)::\(song.baseName)::\(version.id)" }
    }

    nonisolated static func computeRecentResults(artist: Artist, state: FilterState) -> [RecentResult] {
        var results: [RecentResult] = []
        for era in artist.eras where state.era == nil || state.era == era.name {
            if Task.isCancelled { return [] }
            for (songOrdinal, song) in era.allSongs.enumerated() where songPassesBadgeFilters(song, state: state) {
                for version in song.versions where versionPassesFilters(version, state: state) {
                    let dateStr = [version.leakDate, version.fileDate, version.previewDate]
                        .compactMap { $0 }
                        .first { !$0.isEmpty }
                    guard let dateStr else { continue }
                    results.append(RecentResult(
                        song: song, version: version.playing(version.recentLeakLink), era: era,
                        timestamp: parseLeakDate(dateStr), songOrdinal: songOrdinal
                    ))
                }
            }
        }
        if let sort = state.sort {
            return sort.order(of: results, title: { $0.song.title(standingFor: $0.version) }, version: \.version)
                .map { results[$0] }
        }
        results.sort { $0.timestamp > $1.timestamp }
        return results
    }

    // MARK: - Misc entries

    nonisolated static func groupMiscByEra(
        _ entries: [MiscEntry], eraOrder: [String] = []
    ) -> [MiscEraGroup] {
        var order: [String] = []
        var byEra: [String: [MiscEntry]] = [:]
        for entry in entries {
            if byEra[entry.eraName] == nil { order.append(entry.eraName) }
            byEra[entry.eraName, default: []].append(entry)
        }
        guard !eraOrder.isEmpty else {
            return order.map { MiscEraGroup(eraName: $0, entries: byEra[$0] ?? []) }
        }
        var rank: [String: Int] = [:]
        for (index, name) in eraOrder.enumerated() {
            rank[Self.eraMatchKey(name)] = index
        }
        let sorted = order.enumerated().sorted { lhs, rhs in
            let lhsRank = rank[Self.eraMatchKey(lhs.element)]
            let rhsRank = rank[Self.eraMatchKey(rhs.element)]
            switch (lhsRank, rhsRank) {
            case let (lhsRank?, rhsRank?): return lhsRank == rhsRank ? lhs.offset < rhs.offset : lhsRank < rhsRank
            case (nil, nil):   return lhs.offset < rhs.offset
            case (nil, _):     return false
            case (_, nil):     return true
            }
        }
        return sorted.map { MiscEraGroup(eraName: $0.element, entries: byEra[$0.element] ?? []) }
    }

    nonisolated static func eraMatchKey(_ name: String) -> String {
        name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    nonisolated static func entryPassesFilters(_ entry: MiscEntry, state: FilterState) -> Bool {
        if state.noSnippets && isSnippetLike(available: entry.available, quality: entry.quality) { return false }
        if state.bestOf && !Badge.allCases.contains(where: { $0.isBestOf && entry.name.contains($0.emoji) }) {
            return false
        }
        if state.worstOf && !entry.name.contains(Badge.worst.emoji) { return false }
        return !state.grails || entry.name.contains(Badge.grail.emoji) || entry.name.contains(Badge.wanted.emoji)
    }
}

extension FilteredContent {
    nonisolated func listing(_ entries: [MiscEntry], eraOrder: [String]) -> FilteredContent {
        var content = self
        content.miscResults = entries
        if state.recents {
            let dates = entries.map { ArtistViewModel.parseLeakDate($0.date ?? "") }
            content.miscResults = entries.indices.sorted { dates[$0] > dates[$1] }.map { entries[$0] }
        }
        content.miscEraGroups = ArtistViewModel.groupMiscByEra(content.miscResults, eraOrder: eraOrder)
        return content
    }
}
