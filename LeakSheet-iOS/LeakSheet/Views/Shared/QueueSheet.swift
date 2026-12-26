import SwiftUI

struct QueueSheet: View {
    @Environment(PlayerViewModel.self) private var player
    @Environment(\.dismiss) private var dismiss

    var embedded = false

    @State private var confirmingClear = false

    private static let emptyHint: String = {
        #if os(macOS)
        "Hover a song and use its ⋯ menu, or right-click it."
        #else
        "Swipe left on a song to add it to the queue."
        #endif
    }()

    private var totalCount: Int { player.queue.count + player.upNextCount }

    var body: some View {
        Group {
            if embedded {
                VStack(spacing: 0) {
                    HStack {
                        Text("Queue (\(totalCount))")
                            .font(.subheadline.weight(.semibold))
                        Spacer()
                        if !player.queue.isEmpty {
                            Button("Clear", role: .destructive) { confirmingClear = true }
                                .buttonStyle(.plain)
                                .font(.caption)
                                .foregroundStyle(Color.lsError)
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)

                    Divider().overlay(Color.lsBorder)

                    content
                        .frame(maxHeight: .infinity)
                }
            } else {
                NavigationStack {
                    content
                        .navigationTitle("Queue (\(totalCount))")
                        #if os(iOS)
                        .toolbarTitleDisplayMode(.inline)
                        #endif
                        .toolbar { chrome }
                }
            }
        }
        .confirmationDialog(
            "Clear the queue?",
            isPresented: $confirmingClear,
            titleVisibility: .visible
        ) {
            Button("Clear ^[\(player.queue.count) Track](inflect: true)", role: .destructive) {
                player.clearQueue()
            }
        } message: {
            Text("This can't be undone.")
        }
    }

    private var content: some View {
            Group {
                if player.queue.isEmpty && player.upNext.isEmpty {
                    ContentUnavailableView(
                        "Queue Empty",
                        systemImage: "list.bullet",
                        description: Text(Self.emptyHint)
                    )
                } else {
                    List {
                        ForEach(player.queue) { item in
                            row(item)
                        }
                        .reorderable()
                        if !player.upNext.isEmpty {
                            SwiftUI.Section("Up Next") {
                                ForEach(Array(player.upNext.enumerated()), id: \.offset) { _, item in
                                    upNextRow(item)
                                }
                                if player.upNextCount > player.upNext.count {
                                    Text("\(player.upNextCount - player.upNext.count) more")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                    .reorderContainer(for: QueueItem.self) { difference in
                        applyReorder(difference)
                    }
                    .listStyle(.plain)
                    .scrollContentBackground(.hidden)
                }
            }
            .background(Color.lsBackground)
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
                if let index = index(of: item) { player.playFromQueue(at: index) }
            } label: {
                Image(systemName: "play.circle")
                    .foregroundStyle(.secondary)
                    .frame(width: Metrics.hitTarget, height: Metrics.hitTarget)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Play \(item.version.name)")
        }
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

    private func upNextRow(_ item: PlaybackListItem) -> some View {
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

    @ToolbarContentBuilder
    private var chrome: some ToolbarContent {
        if !player.queue.isEmpty {
            ToolbarItem(placement: .destructiveAction) {
                Button("Clear", role: .destructive) { confirmingClear = true }
                    .foregroundStyle(Color.lsError)
            }
        }
        ToolbarItem(placement: .confirmationAction) {
            Button("Done") { dismiss() }
        }
    }

    private var queueArtPlaceholder: some View {
        ArtworkPlaceholder(cornerRadius: 6)
            .frame(width: 40, height: 40)
    }
}
