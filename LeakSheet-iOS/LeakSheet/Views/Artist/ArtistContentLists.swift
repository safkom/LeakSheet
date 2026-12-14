import SwiftUI

// MARK: - Content tabs

struct ContentTabsView: View {
    let viewModel: ArtistViewModel

    static func tabIcon(for kind: String) -> String {
        switch kind {
        case "misc": return "film.stack"
        case "music_videos": return "video"
        case "released": return "music.note.list"
        case "stems": return "waveform.path"
        default: return "square.grid.2x2"
        }
    }

    static func labelText(for name: String) -> String {
        let rest = name.unicodeScalars.drop { scalar in
            scalar.properties.isWhitespace || (scalar.value > 0x7F && (
                scalar.properties.isEmoji || scalar.properties.isEmojiModifier
                    || scalar.value == 0xFE0F || scalar.value == 0x200D || scalar.value == 0x20E3))
        }
        let text = String(rest)
        return text.isEmpty ? name : text
    }

    var body: some View {
        HStack(spacing: 4) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 2) {
                    TabButton(label: "Unreleased", icon: "waveform", isSelected: viewModel.selectedTabKey == nil) {
                        viewModel.selectTab(nil)
                    }
                    ForEach(viewModel.availableTabs) { tab in
                        TabButton(
                            label: Self.labelText(for: tab.name),
                            icon: Self.tabIcon(for: tab.kind),
                            isSelected: viewModel.selectedTabKey == tab.id
                        ) {
                            viewModel.selectTab(tab.id)
                        }
                    }
                }
                .padding(.leading, 12)
            }
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Tracker sections")

            FilterMenu(viewModel: viewModel)
                .padding(.trailing, 12)
        }
    }
}

private struct TabButton: View {
    let label: String
    let icon: String
    let isSelected: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: 4) {
                Label(label, systemImage: icon)
                    .font(.subheadline.weight(isSelected ? .semibold : .regular))
                    .foregroundStyle(isSelected ? .primary : .secondary)
                    .lineLimit(1)
                    .fixedSize()
                Capsule()
                    .fill(isSelected ? Color.lsAccent : .clear)
                    .frame(height: 3)
            }
            .padding(.horizontal, 10)
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
    }
}

struct FilterMenu: View {
    let viewModel: ArtistViewModel

    private var onSongTree: Bool { viewModel.selectedTabKey == nil }

    private var activeCount: Int {
        onSongTree
            ? [
                viewModel.bestOf,
                viewModel.worstOf,
                viewModel.grails,
                viewModel.recents,
                viewModel.noSnippets
            ].filter { $0 }.count
            : (viewModel.noSnippets ? 1 : 0)
    }

    var body: some View {
        Menu {
            if onSongTree {
                SwiftUI.Section("Show only") {
                    Toggle(isOn: binding(
                        viewModel.bestOf,
                        viewModel.toggleBestOf
                    )) { Label("Best Of", systemImage: "star.fill") }
                    Toggle(isOn: binding(viewModel.worstOf, viewModel.toggleWorstOf)) { Label(
                        "Worst Of",
                        systemImage: "hand.thumbsdown"
                    ) }
                    Toggle(isOn: binding(viewModel.grails, viewModel.toggleGrails)) { Label(
                        "Grails & Wanted",
                        systemImage: "trophy.fill"
                    ) }
                }
                Toggle(isOn: binding(
                    viewModel.recents,
                    viewModel.toggleRecents
                )) { Label("Recently Leaked", systemImage: "clock") }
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

    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        let results = viewModel.content.searchResults
        if results.isEmpty {
            ContentUnavailableView.search(text: viewModel.content.state.query)
                .padding(.top, 40)
        } else {
            Text("\(results.count) result\(results.count == 1 ? "" : "s")")
                .font(.caption.weight(.medium))
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 16)
                .padding(.top, 4)
                .padding(.bottom, 4)

            ForEach(results.enumerated(), id: \.element.id) { idx, result in
                SongRowView(
                    song: result.song,
                    version: result.version,
                    artistName: artistName,
                    artistSlug: artistSlug,
                    sourceUrl: sourceUrl,
                    eraName: result.era.name,
                    eraArt: result.era.artUrl,
                    showVersionBadge: true,
                    onPlay: { _ in
                        playWithinList(
                            results.map { (version: $0.version, era: $0.era, id: $0.id) },
                            tappedId: result.id
                        )
                    },
                    onShowDescription: onShowDescription
                )
                .contentShape(Rectangle())
                .accessibilityAddTraits(.isButton)
                .onTapGesture {
                    onShowDescription(DescriptionSheet.Payload(
                        song: result.song, version: result.version,
                        artistName: artistName, artistSlug: artistSlug,
                        eraName: result.era.name, eraArt: result.era.artUrl
                    ))
                }
                .songPanel(
                    viewModel.eraDisplay[result.era.name],
                    isFirst: idx == 0 || results[idx - 1].era.name != result.era.name,
                    isLast: idx == results.count - 1
                        || results[idx + 1].era.name != result.era.name
                )
            }
        }
    }

    private func playWithinList(_ entries: [(version: SongVersion, era: Era, id: String)], tappedId: String) {
        let streamable = entries.filter { $0.version.isStreamable }
        guard let idx = streamable.firstIndex(where: { $0.id == tappedId }) else { return }
        let items = streamable.map {
            PlaybackListItem(
                version: $0.version,
                artistName: artistName,
                eraName: $0.era.name,
                artUrl: $0.era.artUrl ?? "",
                artistSlug: artistSlug
            )
        }
        player.playInList(items, startAt: idx)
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
