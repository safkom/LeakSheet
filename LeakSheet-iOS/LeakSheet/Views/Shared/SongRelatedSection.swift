import SwiftUI

struct SongRelatedSection: View {
    let groups: [ArtistViewModel.RelatedGroup]
    let linkedSongs: [SongPage.Entry]
    let artistName: String
    let artistSlug: String
    let eraArt: (String) -> String?
    let onOpen: (SongDetailPayload) -> Void

    @Environment(PlayerViewModel.self) private var player
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var expanded: Set<String> = []
    @State private var safariItem: SafariItem?
    @State private var embedItem: EmbedItem?

    private static let linkedID = "linked-songs"

    var body: some View {
        if !groups.isEmpty || !linkedSongs.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("Related")
                    .font(.headline)
                    .accessibilityAddTraits(.isHeader)
                ForEach(groups) { group in
                    disclosure(ContentTabsView.labelText(for: group.name), count: group.entries.count, id: group.id) {
                        ForEach(group.entries) { entryRow($0, in: group) }
                    }
                }
                if !linkedSongs.isEmpty {
                    disclosure("Linked Songs", count: linkedSongs.count, id: Self.linkedID) {
                        ForEach(linkedSongs, content: linkedRow)
                    }
                }
            }
            .webSheet(item: $safariItem)
            .sheet(item: $embedItem) { EmbedPlayerView(item: $0) }
        }
    }

    private func disclosure(
        _ title: String, count: Int, id: String, @ViewBuilder content: () -> some View
    ) -> some View {
        let isOpen = expanded.contains(id)
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                Haptics.light()
                withAnimation(reduceMotion ? nil : .snappy(duration: 0.25)) {
                    expanded.formSymmetricDifference([id])
                }
            } label: {
                HStack(spacing: 8) {
                    Text(title)
                        .font(.subheadline.weight(.medium))
                    Text(count.formatted())
                        .font(.subheadline.monospacedDigit())
                        .foregroundStyle(.secondary)
                    Spacer()
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                        .rotationEffect(.degrees(isOpen ? 90 : 0))
                }
                .padding(.horizontal, 12)
                .frame(minHeight: Metrics.hitTarget)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(title), \(count)")
            .accessibilityValue(isOpen ? "Expanded" : "Collapsed")
            if isOpen {
                content()
                    .padding(.horizontal, 4)
            }
        }
        .background(Color.lsCard, in: RoundedRectangle(cornerRadius: 10))
    }

    private func entryRow(_ entry: MiscEntry, in group: ArtistViewModel.RelatedGroup) -> some View {
        MiscEntryRowView(
            entry: entry, artistName: artistName, artistSlug: artistSlug, eraArt: eraArt(entry.eraName),
            onPlay: { _ in
                guard let list = group.entries.playback(
                    from: entry, artistName: artistName, artistSlug: artistSlug, eraArt: eraArt
                ) else { return }
                player.playInList(list.items, startAt: list.start)
            },
            onShowDescription: onOpen,
            onSelectLink: { link in
                if let embed = EmbedItem(link) {
                    embedItem = embed
                } else {
                    safariItem = URL(string: link.url).map(SafariItem.init)
                }
            }
        )
        .contentShape(Rectangle())
        .accessibilityAddTraits(.isButton)
        .onTapGesture { open(entry.asSongVersion, song: nil, eraName: entry.eraName, entry: entry) }
    }

    private func linkedRow(_ entry: SongPage.Entry) -> some View {
        let count = entry.song?.allVersions.count ?? 1
        return Button {
            open(entry.version, song: entry.song, eraName: entry.eraName, entry: nil)
        } label: {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(entry.song?.baseName ?? entry.version.titleWithoutTag)
                        .font(.subheadline)
                    Text(count == 1 ? entry.eraName : "\(entry.eraName) · \(count) versions")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.tertiary)
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 8)
            .frame(minHeight: Metrics.hitTarget)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .rowHoverHighlight()
    }

    private func open(_ version: SongVersion, song: Song?, eraName: String, entry: MiscEntry?) {
        onOpen(SongDetailPayload(
            song: song, version: version, artistName: artistName, artistSlug: artistSlug,
            eraName: eraName, eraArt: eraArt(eraName), entry: entry
        ))
    }
}
