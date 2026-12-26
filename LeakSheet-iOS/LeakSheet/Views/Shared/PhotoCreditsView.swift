import SwiftUI

struct PhotoCreditsView: View {
    struct Credit: Identifiable {
        let names: [String]
        let photo: ArtistPhoto
        var id: String { photo.page }
    }

    @Environment(\.dismiss) private var dismiss
    @State private var credits: [Credit]?
    @State private var error: String?

    static func credits(
        from artists: [DiscoveryArtist], recents: [RecentTrackersManager.RecentTracker] = []
    ) -> [Credit] {
        var names: [ArtistPhoto: Set<String>] = [:]
        for (name, photo) in artists.map({ ($0.name, $0.photo) }) + recents.map({ ($0.name, $0.photo) }) {
            guard let photo else { continue }
            names[photo, default: []].insert(LibraryMatcher.searchTitle(name))
        }
        return names
            .map { Credit(names: $0.value.sorted(by: Self.inOrder), photo: $0.key) }
            .sorted { Self.inOrder($0.names[0], $1.names[0]) }
    }

    private static func inOrder(_ lhs: String, _ rhs: String) -> Bool {
        lhs.localizedCaseInsensitiveCompare(rhs) == .orderedAscending
    }

    var body: some View {
        NavigationStack {
            content
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color.lsBackground)
                .navigationTitle("Photo Credits")
                #if os(iOS)
                .toolbarTitleDisplayMode(.inline)
                #endif
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") { dismiss() }
                    }
                }
        }
        #if os(macOS)
        .frame(width: 440, height: 480)
        #endif
        .task { await load() }
    }

    @ViewBuilder
    private var content: some View {
        if let credits {
            List {
                SwiftUI.Section {
                    ForEach(credits, content: row)
                } header: {
                    Text("Artist photos come from Wikimedia Commons. They are cropped to a square.")
                        .font(.footnote)
                        .textCase(nil)
                }
            }
            .scrollContentBackground(.hidden)
        } else if let error {
            ContentUnavailableView {
                Label("Failed to Load", systemImage: "wifi.exclamationmark")
            } description: {
                Text(error)
            } actions: {
                Button("Retry") { Task { await load() } }
                    .buttonStyle(.borderedProminent)
            }
        } else {
            ProgressView()
        }
    }

    private func row(_ credit: Credit) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(credit.names.joined(separator: ", "))
                .font(.subheadline.weight(.medium))
            if !credit.photo.author.isEmpty {
                Text("Photo by \(credit.photo.author)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            HStack(spacing: 16) {
                if let page = URL(string: credit.photo.page) {
                    link("Original photo", to: page)
                }
                if let licence = credit.photo.licenseUrl.flatMap(URL.init(string:)) {
                    link(credit.photo.license, to: licence)
                } else {
                    Text(credit.photo.license)
                        .foregroundStyle(.secondary)
                }
            }
            .font(.caption)
            .buttonStyle(.borderless)
        }
        .padding(.top, 6)
    }

    private func link(_ title: String, to destination: URL) -> some View {
        Link(destination: destination) {
            Text(title)
                .frame(minHeight: Metrics.hitTarget)
                .contentShape(.rect)
        }
    }

    private func load() async {
        error = nil
        do {
            credits = Self.credits(
                from: try await APIClient.shared.fetchTrackers(), recents: RecentTrackersManager.shared.trackers
            )
        } catch where error is CancellationError || (error as? URLError)?.code == .cancelled {
        } catch {
            self.error = error.localizedDescription
        }
    }
}
