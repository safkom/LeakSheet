#if os(macOS)
import SwiftUI

struct MacSidebar: View {
    @Binding var selection: MacSelection?
    @Environment(RecentTrackersManager.self) private var recents

    @State private var showClearConfirm = false

    var body: some View {
        List(selection: $selection) {
            SwiftUI.Section {
                Label("Browse", systemImage: "magnifyingglass")
                    .tag(MacSelection.browse)
                Label("Favourites", systemImage: "heart.fill")
                    .tag(MacSelection.favourites)
            }

            if !recents.trackers.isEmpty {
                SwiftUI.Section("Trackers") {
                    ForEach(recents.trackers) { entry in
                        MacTrackerRow(entry: entry)
                            .tag(MacSelection.tracker(slug: entry.slug))
                            .contextMenu {
                                if MacUIState.shared.tracker(entry.slug) != nil {
                                    Button("Refresh") {
                                        selection = .tracker(slug: entry.slug)
                                        MacUIState.shared.refreshToken += 1
                                    }
                                }
                                Button("Copy Tracker URL") { Pasteboard.copy(entry.sourceUrl) }
                                    .disabled(entry.sourceUrl.isEmpty)
                                Divider()
                                Button("Remove from Sidebar", role: .destructive) {
                                    remove(entry)
                                }
                            }
                    }
                }
            }
        }
        .onDeleteCommand {
            guard case .tracker(let slug) = selection,
                  let entry = recents.trackers.first(where: { $0.slug == slug })
            else { return }
            remove(entry)
        }
        .navigationSplitViewColumnWidth(min: 200, ideal: 232, max: 320)
        .safeAreaInset(edge: .bottom) {
            if !recents.trackers.isEmpty {
                HStack {
                    Spacer()
                    Button("Clear", role: .destructive) { showClearConfirm = true }
                        .buttonStyle(.plain)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
            }
        }
        .confirmationDialog(
            "Clear all \(recents.trackers.count) trackers from the sidebar?",
            isPresented: $showClearConfirm,
            titleVisibility: .visible
        ) {
            Button("Clear", role: .destructive) {
                for entry in recents.trackers { MacUIState.shared.forget(slug: entry.slug) }
                recents.clearAll()
                if case .tracker = selection { selection = .browse }
            }
            Button("Cancel", role: .cancel) {}
        }
    }

    private func remove(_ entry: RecentTrackersManager.RecentTracker) {
        if selection == .tracker(slug: entry.slug) { selection = .browse }
        MacUIState.shared.forget(slug: entry.slug)
        recents.remove(entry)
    }
}

private struct MacTrackerRow: View {
    let entry: RecentTrackersManager.RecentTracker

    var body: some View {
        HStack(spacing: 8) {
            Group {
                if let artUrl = entry.artUrl {
                    CachedImage(url: APIClient.shared.imageProxyURL(for: artUrl, width: 128), maxPixelSize: 128) {
                        placeholder
                    }
                } else {
                    placeholder
                }
            }
            .frame(width: 22, height: 22)
            .clipShape(RoundedRectangle(cornerRadius: 4))

            Text(entry.name)
                .lineLimit(1)
                .truncationMode(.tail)
        }
    }

    private var placeholder: some View {
        Text(Format.initials(entry.name))
            .font(.system(size: 9, weight: .bold))
            .foregroundStyle(.secondary)
            .frame(width: 22, height: 22)
            .background(Color.lsCard)
    }
}
#endif
