import SwiftUI

struct RecentTrackersShelfView: View {
    @Environment(RecentTrackersManager.self) private var recents

    var loadingURL: String?
    var onSelect: (RecentTrackersManager.RecentTracker) -> Void

    @State private var showClearConfirm = false

    var body: some View {
        if !recents.trackers.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text("Recent")
                        .font(.headline)
                        .foregroundStyle(.secondary)
                    Spacer()
                    Button("Clear") {
                        showClearConfirm = true
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                }
                .padding(.horizontal, 20)

                ScrollView(.horizontal) {
                    HStack(alignment: .top, spacing: 14) {
                        ForEach(recents.trackers) { entry in
                            Button { onSelect(entry) } label: { tile(entry) }
                                .buttonStyle(.plain)
                                .contextMenu {
                                    Button("Remove from Recents", systemImage: "trash", role: .destructive) {
                                        recents.remove(entry)
                                    }
                                }
                        }
                    }
                    .padding(.horizontal, 20)
                }
                .scrollIndicators(.hidden)
            }
            .confirmationDialog(
                "Clear all \(recents.trackers.count) recent trackers?",
                isPresented: $showClearConfirm,
                titleVisibility: .visible
            ) {
                Button("Clear", role: .destructive) { recents.clearAll() }
                Button("Cancel", role: .cancel) {}
            }
        }
    }

    private func tile(_ entry: RecentTrackersManager.RecentTracker) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            ArtistThumbnail(name: entry.name, imageUrl: entry.imageUrl, size: 120, cornerRadius: 10)
                .overlay {
                    if entry.sourceUrl == loadingURL {
                        ProgressView()
                            .padding(12)
                            .background(.regularMaterial, in: .circle)
                    }
                }
            Text(entry.name)
                .font(.subheadline.weight(.medium))
                .lineLimit(2)
            Text(Format.count(entry.totalVersions, "track"))
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
        .frame(width: 120, alignment: .leading)
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
    }
}
