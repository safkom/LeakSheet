#if os(macOS)
import SwiftUI

extension MacArtistView {
    // MARK: - Content

    @ViewBuilder
    func content(_ rows: [MacListRow]) -> some View {
        if case .entries(let tabKey) = viewModel.content.page {
            miscContent(tabKey)
        } else if openEra == nil && viewModel.isFiltering && rows.isEmpty && viewModel.content.eras.isEmpty {
            ProgressView()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if openEra == nil && !isFlatMode {
            eraGridContent
        } else if rows.isEmpty {
            VStack(spacing: 0) {
                pageHeader
                    .frame(maxWidth: Metrics.contentMaxWidth)
                emptyState
            }
        } else {
            songList(rows)
        }
    }

    private func miscContent(_ tabKey: String) -> some View {
        ScrollView {
            VStack(spacing: 0) {
                pageHeader
                LazyVStack(spacing: 0) {
                    MiscListView(
                        viewModel: viewModel,
                        artistName: artist.name,
                        artistSlug: artist.slug,
                        eraArtByLowercasedName: eraArtByLowercasedName,
                        onShowDescription: showDetails,
                        onOpenLink: openLink
                    )
                }
                .id(tabKey)
                .padding(.bottom, 12)
            }
            .frame(maxWidth: Metrics.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
    }

    private var eraGridContent: some View {
        ScrollView {
            VStack(spacing: 0) {
                pageHeader
                MacEraGrid(
                    viewModel: viewModel,
                    onSelect: { eraName in
                        viewModel.openEra(eraName)
                        uiState.selectedSong = nil
                    },
                    onInfo: showEraInfo
                )
            }
            .frame(maxWidth: Metrics.contentMaxWidth)
            .frame(maxWidth: .infinity)
        }
    }

    private func songList(_ rows: [MacListRow]) -> some View {
        let listID = openEra ?? "\(viewModel.content.page)"
        let page = viewModel.content.page
        let onSort: ((SongSort.Key) -> Void)? = page == .groups ? nil : { viewModel.sort(by: $0) }
        return MacSongList(
            rows: rows,
            artistName: artist.name,
            artistSlug: artist.slug,
            sourceUrl: artist.sourceUrl,
            rowsAreVersions: page != .eras,
            columns: MacSongColumn.filled(in: listedVersions, mixesEras: mixesEras),
            sort: viewModel.content.state.sort,
            onSort: onSort,
            isOpen: { viewModel.isSongExpanded(eraName: $0, ordinal: $1) },
            onToggleExpansion: openEra == nil || page != .eras ? nil : { eraName, ordinal in
                viewModel.toggleSongExpansion(eraName: eraName, ordinal: ordinal)
            },
            onPlay: { version, row in play(version, from: row, in: rows) },
            onChoose: { viewModel.choose($0.section) },
            onOpenLink: openLink,
            onShowDescription: showDetails,
            onSelect: { row in
                uiState.selectedSong = row?.payload(artistName: artist.name, artistSlug: artist.slug)
            },
            onRowAppear: page == .recents ? { viewModel.recentAppeared(at: $0) } : nil,
            header: { pageHeader }
        )
        .id(listID)
        .onChange(of: listID) { _, _ in uiState.selectedSong = nil }
        .frame(maxWidth: Metrics.contentMaxWidth)
        .frame(maxWidth: .infinity)
    }

    private var listedVersions: [SongVersion] {
        let content = viewModel.content
        switch content.page {
        case .entries: return []
        case .groups, .songResults: return content.searchResults.map(\.version)
        case .recents: return content.recentResults.map(\.version)
        case .eras:
            guard let openEra else { return content.eras.flatMap(\.allSongs).compactMap(\.bestPlayableVersion) }
            return viewModel.filteredEra(named: openEra)?.allSongs.flatMap(\.versions) ?? []
        }
    }

    private var mixesEras: Bool {
        openEra == nil && (viewModel.content.page != .eras || sortsAllEras)
    }

    private var sortsAllEras: Bool {
        viewModel.content.state.sort != nil && viewModel.content.state.era == nil
    }

    @ViewBuilder
    private var emptyState: some View {
        if !viewModel.content.state.query.isEmpty {
            ContentUnavailableView.search(text: viewModel.content.state.query)
        } else if let openEra, let title = Self.emptyTitle(for: viewModel.content.state, era: openEra) {
            ContentUnavailableView {
                Label(title, systemImage: "line.3.horizontal.decrease.circle")
            } actions: {
                Button("Show all eras") { viewModel.openEra(nil) }
            }
        } else if viewModel.content.page == .recents {
            ContentUnavailableView(
                "No Recent Leaks", systemImage: "clock",
                description: Text("No versions carry a leak or file date.")
            )
        } else if isFlatMode {
            ContentUnavailableView(
                "No Matches", systemImage: "line.3.horizontal.decrease.circle",
                description: Text("Nothing matches the current filters.")
            )
        } else {
            ContentUnavailableView(
                "No Songs", systemImage: "music.note.list",
                description: Text("This era has no songs yet.")
            )
        }
    }

    static func emptyTitle(for state: FilterState, era: String) -> String? {
        if state.bestOf { return "No Best Of songs in \(era)" }
        if state.worstOf { return "No Worst Of songs in \(era)" }
        if state.grails { return "No Grails & Wanted songs in \(era)" }
        if state.recents { return "No songs with a date in \(era)" }
        return state.noSnippets ? "Hide Snippets leaves no songs in \(era)" : nil
    }

    // MARK: - Rows

    var visibleRows: [MacListRow] {
        switch viewModel.content.page {
        case .entries:
            return []
        case .groups:
            return viewModel.content.searchGroups.flatMap { group in
                [.groupHeading(group)] + group.previewRows.map {
                    .match($0, group: group, eraArt: eraArt($0.item.eraName))
                }
            }
        case .songResults:
            return rows(of: viewModel.content.searchResults)
        case .recents:
            return viewModel.visibleRecents.map {
                .song(
                    $0.song,
                    version: $0.version,
                    eraName: $0.era.name,
                    eraArt: $0.era.artUrl,
                    ordinal: $0.songOrdinal
                )
            }
        case .eras:
            if let openEra { return rows(forEra: openEra) }
            guard viewModel.content.state.hasBadgeFilter else { return [] }
            return sortsAllEras ? rows(of: viewModel.content.sortedSongs) : flatEraRows
        }
    }

    private func rows(of results: [ArtistViewModel.SearchResult]) -> [MacListRow] {
        results.map {
            .song($0.song, version: $0.version, eraName: $0.era.name, eraArt: $0.era.artUrl, ordinal: $0.songOrdinal)
        }
    }

    private var flatEraRows: [MacListRow] {
        var out: [MacListRow] = []
        for era in viewModel.content.eras {
            let songs = era.allSongs
            guard !songs.isEmpty else { continue }
            out.append(.eraHeader(era.era, songCount: songs.count))
            for (ordinal, song) in songs.enumerated() {
                out.append(.song(
                    song, version: song.bestPlayableVersion ?? song.versions.first,
                    eraName: era.era.name, eraArt: era.era.artUrl, ordinal: ordinal
                ))
            }
        }
        return out
    }

    private func rows(forEra name: String) -> [MacListRow] {
        viewModel.eraRows.compactMap { row -> MacListRow? in
            guard row.eraName == name else { return nil }
            switch row {
            case .card, .divider, .eraGap:
                return nil
            case .groupHeader(let text, _, _):
                return .header(text, id: row.id)
            case .sectionHeader(let sectionName, _, _, _, _):
                return .header(sectionName, id: row.id)
            case .song(let song, let eraName, let eraArt, _, _, _, let ordinal):
                return .song(
                    song, version: song.bestPlayableVersion ?? song.versions.first,
                    eraName: eraName, eraArt: eraArt, ordinal: ordinal
                )
            case .version(let version, let index, let song, let eraName, let eraArt, _, let songOrdinal):
                return .version(
                    version, song: song, eraName: eraName, eraArt: eraArt,
                    index: index, ordinal: songOrdinal
                )
            }
        }
    }

    // MARK: - Actions

    func showEraInfo(_ name: String) {
        uiState.selectedEra = name
        uiState.inspectorTab = .era
        uiState.showInspector = true
    }

    private func showDetails(_ payload: DescriptionSheet.Payload) {
        uiState.selectedSong = payload
        uiState.inspectorTab = .details
        uiState.showInspector = true
    }

    private func openLink(_ link: MiscLink) {
        if let embed = EmbedItem(link) {
            embedItem = embed
        } else {
            safariItem = URL(string: link.url).map(SafariItem.init)
        }
    }

    // MARK: - Playback

    func play(_ version: SongVersion, from row: MacListRow, in rows: [MacListRow]) {
        if case .match(let match, let group, _) = row {
            guard let list = group.playback(
                from: match.item, artistName: artist.name, artistSlug: artist.slug, eraArt: eraArt
            ) else { return }
            player.playInList(list.items, startAt: list.start)
            return
        }
        if viewModel.content.page == .recents, case .song(_, _, let eraName, _, let ordinal) = row,
           let playback = viewModel.recentPlayback(of: version, eraName: eraName, songOrdinal: ordinal) {
            player.playInList(playback.items, startAt: playback.startAt)
            return
        }
        guard let eraName = row.eraName else { return }
        if openEra == eraName,
           let filtered = viewModel.filteredEra(named: eraName) {
            player.playInEra(
                version, eraName: eraName, artistName: artist.name,
                artUrl: filtered.era.artUrl ?? "",
                versions: filtered.streamableVersions, artistSlug: artist.slug
            )
            return
        }
        let items: [PlaybackListItem] = rows.compactMap { row in
            switch row {
            case .header, .eraHeader, .groupHeading, .match: return nil
            case .song(let song, let rowVersion, let era, let art, _):
                guard let picked = rowVersion ?? song.bestPlayableVersion, picked.isStreamable else { return nil }
                return PlaybackListItem(
                    version: picked,
                    artistName: artist.name,
                    eraName: era,
                    artUrl: art ?? "",
                    artistSlug: artist.slug
                )
            case .version(let rowVersion, _, let era, let art, _, _):
                guard rowVersion.isStreamable else { return nil }
                return PlaybackListItem(
                    version: rowVersion,
                    artistName: artist.name,
                    eraName: era,
                    artUrl: art ?? "",
                    artistSlug: artist.slug
                )
            }
        }
        if let idx = items.firstIndex(where: { $0.version.id == version.id }) {
            player.playInList(items, startAt: idx)
        } else {
            player.playTrack(version, artistName: artist.name, eraName: eraName, artUrl: "", artistSlug: artist.slug)
        }
    }
}
#endif
