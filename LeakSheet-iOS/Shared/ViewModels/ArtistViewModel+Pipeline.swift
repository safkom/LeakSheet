import Foundation
import SwiftUI
import Observation

extension ArtistViewModel {
    // MARK: - Factory

    static let coldStartArtCount = 8

    static func make(
        artist: Artist, openingOn filter: SongFilter = .all, filtersStayInEra: Bool = false
    ) async -> ArtistViewModel {
        let precomputed = await Task.detached(priority: .userInitiated) {
            Precomputed(artist: artist)
        }.value
        let viewModel = ArtistViewModel(artist: artist, precomputed: precomputed)
        viewModel.filtersStayInEra = filtersStayInEra
        await viewModel.open(on: filter)
        await viewModel.warmEraArt(limit: coldStartArtCount)
        return viewModel
    }

    func warmEraArt(limit: Int? = nil) async {
        let eras = limit.map { Array(artist.eras.prefix($0)) } ?? artist.eras
        var seenArt = Set<String>()
        let targets: [(artUrl: String, url: URL)] = eras.compactMap { era in
            guard let art = era.artUrl,
                  eraDisplay[era.name] == nil,
                  seenArt.insert(art).inserted,
                  let url = APIClient.shared.imageProxyURL(for: art, width: 320)
            else { return nil }
            return (art, url)
        }
        guard !targets.isEmpty else { return }

        await withTaskGroup(of: (String, Color)?.self) { group in
            let slots = 4
            var next = 0
            var inFlight = 0
            func addTask() {
                let target = targets[next]
                next += 1
                inFlight += 1
                group.addTask {
                    guard let image = await ImageCache.shared.loadImage(
                        from: target.url, maxPixelSize: 320
                    ) else { return nil }
                    guard let color = await EraColorExtractor.shared.extractColor(
                        fromImage: image, cacheKey: target.artUrl
                    ) else { return nil }
                    return (target.artUrl, color)
                }
            }
            while next < targets.count && inFlight < slots { addTask() }
            while inFlight > 0 {
                let result = await group.next() ?? nil
                inFlight -= 1
                if let (artUrl, color) = result {
                    for era in eras where era.artUrl == artUrl {
                        setEraColor(eraName: era.name, dominant: color)
                    }
                }
                if Task.isCancelled { break }
                if next < targets.count { addTask() }
            }
            group.cancelAll()
        }
    }

    // MARK: - Era colors

    func setColorScheme(_ scheme: ColorScheme) {
        guard scheme != colorScheme else { return }
        colorScheme = scheme
        eraDisplay = eraDisplay.mapValues { EraDisplayColors.derive(from: $0.dominant, in: scheme) }
    }

    func setEraColor(eraName: String, dominant: Color) {
        guard eraDisplay[eraName] == nil, pendingEraColors[eraName] == nil else { return }
        pendingEraColors[eraName] = EraDisplayColors.derive(from: dominant, in: colorScheme)
        scheduleEraColorFlush()
    }

    private func scheduleEraColorFlush() {
        guard !eraColorFlushScheduled else { return }
        eraColorFlushScheduled = true
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.eraColorFlushScheduled = false
            guard !self.pendingEraColors.isEmpty else { return }
            var merged = self.eraDisplay
            for (name, colors) in self.pendingEraColors { merged[name] = colors }
            self.eraDisplay = merged
            self.pendingEraColors.removeAll()
        }
    }

    // MARK: - Debounce

    func scheduleDebounce() {
        debounceTask?.cancel()
        let query = trimmedSearchText
        if query.isEmpty {
            debouncedQuery = ""
            narrowed = nil
            applyFilters()
            return
        }
        if query != debouncedQuery {
            isFiltering = true
        }
        debounceTask = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(200))
            guard !Task.isCancelled else { return }
            self?.debouncedQuery = query
            self?.applyFilters()
        }
    }

    // MARK: - Filter pipeline

    var currentFilterState: FilterState {
        #if os(iOS)
        let bestOf = self.bestOf && !isSearching
        let recents = self.recents && !isSearching
        #endif
        let listsSongs = !isSearching && selectedTabKey == nil
        let sort = songSort ?? (filtersStayInEra && listsSongs && recents ? .newest : nil)
        return FilterState(
            query: debouncedQuery.lowercased(),
            bestOf: bestOf,
            worstOf: worstOf,
            grails: grails,
            recents: recents,
            noSnippets: noSnippets,
            tabKey: selectedTabKey,
            narrowed: isSearching ? narrowed : nil,
            stemsLast: isSearching && Self.putsStemsLast,
            era: listsSongs && sort != nil ? expandedEra : nil,
            sort: sort
        )
    }

    func adoptUserState(from old: ArtistViewModel) async {
        bestOf = old.bestOf
        worstOf = old.worstOf
        grails = old.grails
        recents = old.recents
        noSnippets = old.noSnippets
        selectedTabKey = availableTabs.contains { $0.id == old.selectedTabKey } ? old.selectedTabKey : nil
        debouncedQuery = old.debouncedQuery
        searchQuery = old.searchQuery
        narrowed = old.narrowed.flatMap { section in sections.contains { $0.section == section } ? section : nil }
        colorScheme = old.colorScheme
        let eraNames = Set(artist.eras.map(\.name))
        let openEra = old.expandedEra.flatMap { eraNames.contains($0) ? $0 : nil }
        expandedEra = openEra
        songSort = openEra == old.expandedEra ? old.songSort : nil
        applyFilters()
        await filterTask?.value
        expandedEra = openEra
        expandedSongs = old.expandedSongs.filter { key in
            eraNames.contains { key.hasPrefix($0 + "::") }
        }
        rebuildEraRows()
        let loaded = max(Self.recentsPageSize, old.visibleRecents.count)
        visibleRecents = Array(content.recentResults.prefix(loaded))
    }

    func applyFilters() {
        let previousTask = filterTask
        previousTask?.cancel()
        let state = currentFilterState
        guard state != content.state else {
            isFiltering = false
            rebuildEraRows()
            return
        }
        isFiltering = true
        let artist = self.artist
        let eraStats = self.eraStatsByName
        let searchIndex = self.searchIndex
        let entryIndex = self.entryIndex
        filterTask = Task.detached(priority: .userInitiated) { [weak self] in
            await previousTask?.value
            guard !Task.isCancelled else { return }
            let result = ArtistViewModel.computeContent(
                artist: artist,
                state: state,
                eraStats: eraStats,
                searchIndex: searchIndex,
                entryIndex: entryIndex
            )
            let contexts = ArtistViewModel.filteredEraContexts(artist: artist, state: state, result: result)
            guard !Task.isCancelled else { return }
            await MainActor.run { [weak self] in
                guard let self else { return }
                guard self.currentFilterState == state else { return }
                let isOnlySorted = result.state.unsorted == self.content.state.unsorted
                self.content = result
                self.isFiltering = false
                if contexts != nil || self.eraPlaybackIsFiltered {
                    self.eraPlaybackContexts = contexts ?? self.allEraPlaybackContexts
                    self.eraPlaybackIsFiltered = contexts != nil
                    self.eraPlaybackRevision += 1
                }
                if !isOnlySorted { self.expandedSongs.removeAll() }
                self.resetRecentsWindow()
                self.openOnlyMatchingEra()
                self.rebuildEraRows()
            }
        }
    }

    private func openOnlyMatchingEra() {
        guard !filtersStayInEra, expandedEra == nil, isBadgeFilterActive, content.eras.count == 1 else { return }
        expandedEra = content.eras.first?.era.name
    }

    nonisolated static func filteredEraContexts(
        artist: Artist, state: FilterState, result: FilteredContent
    ) -> [EraSongContext]? {
        let erasView = state.query.isEmpty && !state.recents && state.tabKey == nil
        guard erasView, state != FilterState() else { return nil }
        var kept = result.eras[...]
        return artist.eras.map { era in
            var versions: [SongVersion] = []
            if let first = kept.first, first.era.name == era.name {
                versions = first.streamableVersions
                kept = kept.dropFirst()
            }
            return EraSongContext(
                eraName: era.name, artistName: artist.name, artUrl: era.artUrl ?? "",
                versions: versions, artistSlug: artist.slug
            )
        }
    }

    // MARK: - Recents paging

    private func resetRecentsWindow() {
        visibleRecents = Array(content.recentResults.prefix(Self.recentsPageSize))
    }

    func recentAppeared(at index: Int) {
        let loaded = visibleRecents.count
        guard index >= loaded - 8, loaded < content.recentResults.count else { return }
        visibleRecents = Array(content.recentResults.prefix(loaded + Self.recentsPageSize))
    }

    func recentPlayback(
        of version: SongVersion, eraName: String, songOrdinal: Int
    ) -> (items: [PlaybackListItem], startAt: Int)? {
        content.recentResults
            .first { $0.version.id == version.id && $0.era.name == eraName && $0.songOrdinal == songOrdinal }
            .flatMap { recentPlayback(for: $0.id) }
    }

    func recentPlayback(for resultId: String) -> (items: [PlaybackListItem], startAt: Int)? {
        guard let idx = content.recentStreamIndex[resultId] else { return nil }
        return (content.recentPlaybackItems, idx)
    }
}
