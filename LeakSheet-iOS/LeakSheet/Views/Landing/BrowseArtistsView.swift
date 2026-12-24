import SwiftUI

struct BrowseArtistsView: View {
    var onPick: (String, String?) -> Void

    var embedded = false

    @State private var artists: [DiscoveryArtist] = []
    @State private var searchText = ""
    @State private var loading = false
    @State private var error: String?
    @State private var loadingUrl = ""
    @State private var recommended: [DiscoveryArtist] = []
    @State private var libraryAccess = MusicLibraryService.access
    @State private var recommendTask: Task<Void, Never>?
    @Environment(\.dismiss) private var dismiss
    #if os(macOS)
    @FocusState private var searchFocused: Bool
    #endif

    private var filtered: [DiscoveryArtist] {
        let query = searchText.trimmingCharacters(in: .whitespaces).lowercased()
        guard !query.isEmpty else { return artists }
        return artists.filter { $0.name.lowercased().contains(query) }
    }

    var body: some View {
        if embedded {
            content
        } else {
            NavigationStack {
                content
                    .navigationTitle("Explore Trackers")
                    #if os(iOS)
                    .toolbarTitleDisplayMode(.inline)
                    #endif
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) {
                            Button("Done") { dismiss() }
                        }
                    }
            }
        }
    }

    private var content: some View {
            Group {
                if loading && artists.isEmpty {
                    VStack(spacing: 12) {
                        ProgressView()
                        Text("Loading trackers...")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let error {
                    ContentUnavailableView {
                        Label("Failed to Load", systemImage: "wifi.exclamationmark")
                    } description: {
                        Text(error)
                    } actions: {
                        Button("Retry") { Task { await loadArtists() } }
                            .buttonStyle(.borderedProminent)
                    }
                } else {
                    List {
                        if libraryAccess == .unknown && searchText.isEmpty {
                            Button("Find trackers for my music library", systemImage: "music.note.list") {
                                Task { await recommendFromLibrary(request: true) }
                            }
                            .listRowBackground(Color.clear)
                        }
                        if libraryAccess == .denied && searchText.isEmpty {
                            Label("Music access is off, so there are no recommendations from your library.",
                                  systemImage: "music.note.list")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                                .listRowBackground(Color.clear)
                        }
                        if !recommended.isEmpty && searchText.isEmpty {
                            SwiftUI.Section("For you") { ForEach(recommended, content: row) }
                            SwiftUI.Section("All trackers") { ForEach(filtered, content: row) }
                        } else {
                            ForEach(filtered, content: row)
                        }
                    }
                    .listStyle(.plain)
                    .scrollContentBackground(.hidden)
                    .refreshable {
                        MusicLibraryService.forgetLibrary()
                        await loadArtists(force: true)
                    }
                    #if os(iOS)
                    .searchable(
                        text: $searchText,
                        placement: .navigationBarDrawer(displayMode: .always),
                        prompt: "Search trackers..."
                    )
                    #else
                    .searchable(text: $searchText, prompt: "Search trackers...")
                    .searchFocused($searchFocused)
                    .onChange(of: MacUIState.shared.focusSearchToken) { _, _ in searchFocused = true }
                    #endif
                    .overlay {
                        if filtered.isEmpty && !searchText.isEmpty {
                            ContentUnavailableView.search(text: searchText)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color.lsBackground)
            .task { await loadArtists() }
            .onDisappear { recommendTask?.cancel() }
            .onAppear { loadingUrl = "" }
    }

    private func rowText(_ artist: DiscoveryArtist) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text(artist.name)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                if artist.best == true {
                    Image(systemName: "star.fill")
                        .font(.caption2)
                        .foregroundStyle(Color.lsStar)
                        .accessibilityLabel("Best of")
                }
            }
            HStack(spacing: 6) {
                if let credit = artist.credit, !credit.isEmpty {
                    Text("by \(credit)")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                if artist.upToDate == false {
                    Text("outdated")
                        .font(.caption2)
                        .foregroundStyle(Color.lsWarning)
                }
                if artist.workingLinks == false {
                    Text("dead links")
                        .font(.caption2)
                        .foregroundStyle(Color.lsError)
                }
            }
        }
    }

    private func row(_ artist: DiscoveryArtist) -> some View {
        Button {
            loadingUrl = artist.url
            onPick(artist.url, artist.name)
        } label: {
            HStack(spacing: 12) {
                Text(Format.initials(artist.name))
                    .font(.caption.bold())
                    .foregroundStyle(.secondary)
                    .frame(width: 36, height: 36)
                    .background(Color.lsCard)
                    .clipShape(RoundedRectangle(cornerRadius: 8))

                rowText(artist)
                    .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }

                Spacer()

                if loadingUrl == artist.url {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    Image(systemName: "chevron.right")
                        .font(.caption2)
                        .foregroundStyle(.tertiary)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .listRowBackground(Color.clear)
    }

    private func loadArtists(force: Bool = false) async {
        guard force || artists.isEmpty else { return }
        loading = true
        error = nil
        defer { loading = false }

        do {
            artists = try await APIClient.shared.fetchTrackers()
                .sorted { lhs, rhs in
                    if lhs.best == true && rhs.best != true { return true }
                    if lhs.best != true && rhs.best == true { return false }
                    return lhs.name.localizedCaseInsensitiveCompare(rhs.name) == .orderedAscending
                }
            recommendTask?.cancel()
            recommendTask = Task { await recommendFromLibrary() }
        } catch where error is CancellationError || (error as? URLError)?.code == .cancelled {
        } catch {
            if artists.isEmpty {
                self.error = error.localizedDescription
            }
        }
    }

    private func recommendFromLibrary(request: Bool = false) async {
        if request { _ = await MusicLibraryService.requestAccess() }
        libraryAccess = MusicLibraryService.access
        guard libraryAccess == .granted else { return }
        let library = await MusicLibraryService.libraryArtists()
        guard !Task.isCancelled else { return }
        recommended = LibraryMatcher.recommend(library: library, trackers: artists)
        let missing = LibraryMatcher.unmatched(library: library, trackers: artists, limit: 15)
        let aliases = await ArtistAliasService.shared.aliases(for: missing.map(\.name))
        guard !Task.isCancelled else { return }
        recommended = LibraryMatcher.recommend(library: library, trackers: artists, aliases: aliases)
    }
}
