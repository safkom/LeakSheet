import Foundation

@MainActor
@Observable
final class BrowseViewModel {
    private(set) var artists: [DiscoveryArtist] = []
    private(set) var recommended: [DiscoveryArtist] = []
    private(set) var loading = false
    private(set) var error: String?
    private(set) var libraryAccess = MusicLibraryService.access
    var searchText = ""

    @ObservationIgnored private let fetch: () async throws -> [DiscoveryArtist]
    @ObservationIgnored private var recommendTask: Task<Void, Never>?

    init(fetch: (() async throws -> [DiscoveryArtist])? = nil) {
        self.fetch = fetch ?? { try await APIClient.shared.fetchTrackers() }
    }

    private var query: String { searchText.trimmingCharacters(in: .whitespaces).lowercased() }

    var isSearching: Bool { !query.isEmpty }

    var filtered: [DiscoveryArtist] {
        let query = query
        guard !query.isEmpty else { return artists }
        return artists.filter { $0.name.lowercased().contains(query) }
    }

    func load(force: Bool = false) async {
        guard force || artists.isEmpty else { return }
        loading = true
        error = nil
        defer { loading = false }

        do {
            artists = try await fetch().sorted { lhs, rhs in
                if lhs.best == true && rhs.best != true { return true }
                if lhs.best != true && rhs.best == true { return false }
                return lhs.name.localizedCaseInsensitiveCompare(rhs.name) == .orderedAscending
            }
            RecentTrackersManager.shared.noteListed(artists)
            recommendTask?.cancel()
            recommendTask = Task { await recommendFromLibrary() }
        } catch where error is CancellationError || (error as? URLError)?.code == .cancelled {
        } catch {
            if artists.isEmpty {
                self.error = error.localizedDescription
            }
        }
    }

    func recommendFromLibrary(request: Bool = false) async {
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

    func cancel() { recommendTask?.cancel() }
}
