import SwiftUI

struct SearchGroupsView: View {
    let viewModel: ArtistViewModel
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let eraArt: (String) -> String?
    let onShowDescription: (DescriptionSheet.Payload) -> Void
    let onOpenLink: (MiscLink) -> Void

    var body: some View {
        if viewModel.content.searchGroups.isEmpty {
            ContentUnavailableView.search(text: viewModel.content.state.query)
                .padding(.top, 40)
        } else {
            ForEach(viewModel.content.searchGroups) { group in
                SearchGroupHeading(group: group) { viewModel.choose(group.section) }
                    .padding(.horizontal, 16)
                ForEach(group.previewRows) { row in
                    rowView(row.item, in: group)
                        .songPanel(
                            viewModel.eraDisplay[row.item.eraName], isFirst: row.startsEra, isLast: row.endsEra
                        )
                }
            }
        }
    }

    @ViewBuilder
    private func rowView(_ item: SearchGroup.Item, in group: SearchGroup) -> some View {
        switch item {
        case .song(let result):
            SearchResultRow(
                result: result,
                results: group.songs,
                artistName: artistName,
                artistSlug: artistSlug,
                sourceUrl: sourceUrl,
                onShowDescription: onShowDescription
            )
        case .entry(let entry):
            TabEntryRow(
                entry: entry,
                entries: group.entries,
                artistName: artistName,
                artistSlug: artistSlug,
                eraArt: eraArt,
                onShowDescription: onShowDescription,
                onOpenLink: onOpenLink
            )
        }
    }
}

struct SearchGroupHeading: View {
    let group: SearchGroup
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Image(systemName: group.icon)
                    .font(.headline)
                    .frame(width: 26)
                    .accessibilityHidden(true)
                Text(group.name)
                    .font(.headline)
                Text(group.count.formatted())
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(.secondary)
                Spacer(minLength: 8)
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(.isHeader)
        .accessibilityHint("Shows all matches")
    }
}

// MARK: - Rows shared with the full lists

struct SearchResultRow: View {
    let result: ArtistViewModel.SearchResult
    let results: [ArtistViewModel.SearchResult]
    let artistName: String
    let artistSlug: String
    let sourceUrl: String?
    let onShowDescription: (DescriptionSheet.Payload) -> Void

    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        SongRowView(
            song: result.song,
            version: result.version,
            artistName: artistName,
            artistSlug: artistSlug,
            sourceUrl: sourceUrl,
            eraName: result.era.name,
            eraArt: result.era.artUrl,
            showVersionBadge: true,
            onPlay: { _ in play() },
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
    }

    private func play() {
        guard let list = results.playback(
            from: result.id, artistName: artistName, artistSlug: artistSlug
        ) else { return }
        player.playInList(list.items, startAt: list.start)
    }
}

struct TabEntryRow: View {
    let entry: MiscEntry
    let entries: [MiscEntry]
    let artistName: String
    let artistSlug: String
    let eraArt: (String) -> String?
    let onShowDescription: (DescriptionSheet.Payload) -> Void
    let onOpenLink: (MiscLink) -> Void
    var onMark: ((SongDetailPayload) -> Void)?

    @Environment(PlayerViewModel.self) private var player

    var body: some View {
        MiscEntryRowView(
            entry: entry,
            artistName: artistName,
            artistSlug: artistSlug,
            eraArt: eraArt(entry.eraName),
            onPlay: { _ in play() },
            onShowDescription: onShowDescription,
            onSelectLink: onOpenLink
        )
        .contentShape(Rectangle())
        .accessibilityAddTraits(.isButton)
        .onTapGesture {
            (onMark ?? onShowDescription)(DescriptionSheet.Payload(
                song: nil, version: entry.asSongVersion,
                artistName: artistName, artistSlug: artistSlug,
                eraName: entry.eraName, eraArt: eraArt(entry.eraName), entry: entry
            ))
            #if os(macOS)
            if MacClick.isDouble { play() }
            #endif
        }
        #if os(macOS)
        .modifier(MacEntryMark(entryID: entry.id))
        #endif
    }

    private func play() {
        Haptics.light()
        guard let list = entries.playback(
            from: entry, artistName: artistName, artistSlug: artistSlug, eraArt: eraArt
        ) else { return }
        player.playInList(list.items, startAt: list.start)
    }
}
