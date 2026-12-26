import SwiftUI

struct QueueList: View {
    @Environment(PlayerViewModel.self) private var player

    @State private var confirmingClear = false

    var body: some View {
        List {
            #if os(macOS)
            if !player.queue.isEmpty {
                SwiftUI.Section { ownRows } header: { ownHeading }
            }
            #else
            ownRows
            #endif
            if !player.upNext.isEmpty {
                SwiftUI.Section(upNextHeading) { upNextRows }
            }
        }
        .reorderContainer(for: QueueItem.self) { difference in
            applyReorder(difference)
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .confirmsClearingQueue($confirmingClear)
    }

    private var ownRows: some DynamicViewContent {
        ForEach(player.queue) { item in
            row(item)
        }
        .reorderable()
    }

    #if os(macOS)
    private var ownHeading: some View {
        HStack {
            Text("Your queue · \(player.queue.count)")
                .accessibilityAddTraits(.isHeader)
            Spacer()
            Button("Clear", role: .destructive) { confirmingClear = true }
                .buttonStyle(.plain)
                .font(.caption)
                .foregroundStyle(Color.lsError)
        }
    }
    #endif

    private var upNextHeading: String {
        #if os(macOS)
        "Up next · \(player.upNextCount)"
        #else
        "Up Next"
        #endif
    }

    @ViewBuilder
    private var upNextRows: some View {
        ForEach(numberedUpNext) { row in
            upNextRow(row.item, at: row.offset)
        }
        if player.upNextCount > player.upNext.count {
            Text("\(player.upNextCount - player.upNext.count) more")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var numberedUpNext: [UpNextRow] {
        player.upNext.enumerated().map { offset, item in
            UpNextRow(id: "up-next-\(player.upNextCount - offset)-\(item.version.id)", offset: offset, item: item)
        }
    }

    private func queueRowText(_ item: QueueItem) -> some View {
    VStack(alignment: .leading, spacing: 3) {
        HStack(spacing: 5) {
            if let rawBadge = item.version.badge, let badge = Badge(rawValue: rawBadge) {
                Text(badge.emoji)
                    .font(.caption)
                    .accessibilityLabel(badge.label)
            }
            TrackTitle(version: item.version)
                .font(.subheadline)
        }
        Text(item.eraName.isEmpty ? item.artistName : "\(item.artistName) · \(item.eraName)")
            .font(.caption2)
            .foregroundStyle(.secondary)
            .lineLimit(1)
        BadgeRowView(version: item.version)
        if let feat = item.version.featuring, !feat.isEmpty {
            HStack(spacing: 3) {
                Text("feat.")
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
                Text(feat)
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
            }
        }
    }
    }

    private func row(_ item: QueueItem) -> some View {
        HStack(spacing: 10) {
            if !item.artUrl.isEmpty {
                CachedImage(url: APIClient.shared.imageProxyURL(for: item.artUrl, width: 128), maxPixelSize: 128) {
                    queueArtPlaceholder
                }
                .frame(width: 40, height: 40)
                .clipShape(RoundedRectangle(cornerRadius: 6))
            } else {
                queueArtPlaceholder
                    .frame(width: 40, height: 40)
            }

            queueRowText(item)

            Spacer()

            Button {
                play(item)
            } label: {
                Image(systemName: "play.circle")
                    .foregroundStyle(.secondary)
                    .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Play \(item.version.name)")
        }
        #if os(macOS)
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { play(item) }
        #endif
        .swipeActions(edge: .trailing) {
            Button(role: .destructive) {
                if let index = index(of: item) { player.removeFromQueue(at: index) }
            } label: {
                Image(systemName: "trash")
            }
            .accessibilityLabel("Remove from queue")
        }
        .contextMenu {
            Button("Remove from Queue", systemImage: "trash", role: .destructive) {
                if let index = index(of: item) { player.removeFromQueue(at: index) }
            }
        }
        .accessibilityAction(named: "Move Up") { move(item, by: -1) }
        .accessibilityAction(named: "Move Down") { move(item, by: 1) }
    }

    private func upNextRow(_ item: PlaybackListItem, at offset: Int) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 5) {
                if item.isInserted {
                    Image(systemName: "sparkles")
                        .font(.caption)
                        .foregroundStyle(Color.lsAccent)
                        .accessibilityHidden(true)
                }
                TrackTitle(version: item.version)
                    .font(.subheadline)
            }
            Text(item.eraName.isEmpty ? item.artistName : "\(item.artistName) · \(item.eraName)")
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            if item.isInserted {
                Text("Suggested")
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        #if os(macOS)
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { player.playUpNext(item, at: offset) }
        .accessibilityLabel { label in
            Text("Play")
            label
        }
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { player.playUpNext(item, at: offset) }
        #endif
    }

    private func play(_ item: QueueItem) {
        if let index = index(of: item) { player.playFromQueue(at: index) }
    }

    private func index(of item: QueueItem) -> Int? {
        player.queue.firstIndex { $0.id == item.id }
    }

    private func move(_ item: QueueItem, by offset: Int) {
        guard let index = index(of: item) else { return }
        let target = index + offset
        guard player.queue.indices.contains(target) else { return }
        player.moveInQueue(from: IndexSet(integer: index), to: offset > 0 ? target + 1 : target)
    }

    private func applyReorder(_ difference: ReorderDifference<QueueItem.ID, ReorderableSingleCollectionIdentifier>) {
        let queue = player.queue
        let source = IndexSet(difference.sources.compactMap { id in
            queue.firstIndex { $0.id == id }
        })
        let destination: Int
        switch difference.destination.position {
        case .before(let id):
            destination = queue.firstIndex { $0.id == id } ?? queue.count
        case .end:
            destination = queue.count
        }
        player.moveInQueue(from: source, to: destination)
    }

    private var queueArtPlaceholder: some View {
        ArtworkPlaceholder(cornerRadius: 6)
            .frame(width: 40, height: 40)
    }
}

private struct UpNextRow: Identifiable {
    let id: String
    let offset: Int
    let item: PlaybackListItem
}
