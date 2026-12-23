import SwiftUI

// MARK: - Filters

struct FilterMenu: View {
    let viewModel: ArtistViewModel

    private var onSongTree: Bool { viewModel.selectedTabKey == nil }

    private var activeCount: Int {
        onSongTree
            ? [viewModel.worstOf, viewModel.grails, viewModel.noSnippets].filter { $0 }.count
            : (viewModel.noSnippets ? 1 : 0)
    }

    var body: some View {
        Menu {
            if onSongTree {
                SwiftUI.Section("Show only") {
                    Toggle(isOn: binding(viewModel.worstOf, viewModel.toggleOnlyWorstOf)) { Label(
                        "Worst Of",
                        systemImage: "hand.thumbsdown"
                    ) }
                    Toggle(isOn: binding(viewModel.grails, viewModel.toggleOnlyGrails)) { Label(
                        "Grails & Wanted",
                        systemImage: "trophy.fill"
                    ) }
                }
            }
            Toggle(isOn: binding(viewModel.noSnippets, viewModel.toggleNoSnippets)) { Label(
                "Hide Snippets",
                systemImage: "waveform.slash"
            ) }
        } label: {
            HStack(spacing: 4) {
                Image(systemName: activeCount > 0
                      ? "line.3.horizontal.decrease.circle.fill"
                      : "line.3.horizontal.decrease.circle")
                if activeCount > 0 {
                    Text(activeCount.formatted())
                        .font(.caption.weight(.bold).monospacedDigit())
                }
            }
            .font(.title3)
            .foregroundStyle(activeCount > 0 ? Color.lsAccent : .secondary)
            .frame(minWidth: Metrics.hitTarget, minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        #if os(iOS)
        .menuActionDismissBehavior(.disabled)
        #endif
        .accessibilityLabel("Filters")
        .accessibilityValue(activeCount == 0 ? "None" : "\(activeCount) on")
    }

    private func binding(_ value: Bool, _ toggle: @escaping () -> Void) -> Binding<Bool> {
        Binding(get: { value }, set: { _ in toggle() })
    }
}

// MARK: - Search results

struct SearchResultsListView: View {
    let viewModel: ArtistViewModel
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let onShowDescription: (DescriptionSheet.Payload) -> Void

    var body: some View {
        let results = viewModel.content.searchResults
        if results.isEmpty {
            ContentUnavailableView.search(text: viewModel.content.state.query)
                .padding(.top, 40)
        } else {
            ForEach(results.enumerated(), id: \.element.id) { idx, result in
                SearchResultRow(
                    result: result,
                    results: results,
                    artistName: artistName,
                    artistSlug: artistSlug,
                    sourceUrl: sourceUrl,
                    onShowDescription: onShowDescription
                )
                .songPanel(
                    viewModel.eraDisplay[result.era.name],
                    isFirst: idx == 0 || results[idx - 1].era.name != result.era.name,
                    isLast: idx == results.count - 1
                        || results[idx + 1].era.name != result.era.name
                )
            }
        }
    }
}

// MARK: - Eras list (flattened lazy rows)

struct ErasListView: View {
    let viewModel: ArtistViewModel
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let onShowDescription: (DescriptionSheet.Payload) -> Void
    let onShowEraInfo: (String) -> Void
    let onColorExtracted: (Color) -> Void

    @Environment(PlayerViewModel.self) private var player
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var hasActiveFilters: Bool {
        viewModel.bestOf || viewModel.worstOf || viewModel.grails || viewModel.noSnippets
    }

    var body: some View {
        if viewModel.eraRows.isEmpty {
            ContentUnavailableView {
                Label(
                    hasActiveFilters ? "No Matches" : "No Songs",
                    systemImage: hasActiveFilters ? "line.3.horizontal.decrease.circle" : "music.note.list"
                )
            } description: {
                Text(hasActiveFilters
                     ? "No songs match the current filters."
                     : "This tracker has no songs yet.")
            }
            .frame(maxWidth: .infinity)
            .padding(.top, 48)
        } else {
            ForEach(viewModel.eraRows) { row in
                EraRowView(
                    row: row,
                    displayColors: viewModel.eraDisplay[row.eraName],
                    artistName: artistName,
                    artistSlug: artistSlug,
                    sourceUrl: sourceUrl,
                    onCardTap: { eraName in
                        withAnimation(reduceMotion ? nil : .spring(duration: 0.3, bounce: 0.1)) {
                            viewModel.toggleEra(eraName)
                        }
                    },
                    onColorExtracted: { eraName, color in
                        viewModel.setEraColor(eraName: eraName, dominant: color)
                        onColorExtracted(color)
                    },
                    onSongTap: handleSongTap,
                    onPlayVersion: playWithEraContext,
                    onShowDescription: onShowDescription,
                    onShowEraInfo: onShowEraInfo
                )
            }
        }
    }

    private func handleSongTap(_ song: Song, eraName: String, eraArt: String?, ordinal: Int) {
        if song.hasMultipleVersions {
            withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.2)) {
                viewModel.toggleSongExpansion(eraName: eraName, ordinal: ordinal)
            }
        } else if let first = song.versions.first {
            onShowDescription(DescriptionSheet.Payload(
                song: song, version: first,
                artistName: artistName, artistSlug: artistSlug,
                eraName: eraName, eraArt: eraArt
            ))
        }
    }

    private func playWithEraContext(_ version: SongVersion, eraName: String) {
        guard let filtered = viewModel.filteredEra(named: eraName) else { return }
        player.playInEra(
            version,
            eraName: eraName,
            artistName: artistName,
            artUrl: filtered.era.artUrl ?? "",
            versions: filtered.streamableVersions,
            artistSlug: artistSlug
        )
    }
}

// MARK: - Misc entries

// MARK: - Recents
