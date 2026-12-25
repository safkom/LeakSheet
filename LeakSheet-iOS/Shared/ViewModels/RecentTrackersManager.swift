import Foundation
import Observation

@MainActor
@Observable
final class RecentTrackersManager {
    static let shared = RecentTrackersManager()

    private static let storageKey = "leaksheet_recent_trackers"
    #if os(macOS)
    private nonisolated static let maxEntries = 200
    #else
    private nonisolated static let maxEntries = 20
    #endif

    var trackers: [RecentTracker] = []
    @ObservationIgnored private var listed: [DiscoveryArtist] = []

    nonisolated struct RecentTracker: Codable, Identifiable, Sendable {
        var id: String { RecentTrackersManager.identityKey(sourceUrl: sourceUrl, slug: slug) }
        let name: String
        let slug: String
        let sourceUrl: String
        let totalSongs: Int
        let totalVersions: Int
        let artUrl: String?
        let availableCount: Int
        let snippetCount: Int
        var photo: ArtistPhoto?

        var imageUrl: String? { photo?.url ?? artUrl }

        init(
            name: String, slug: String, sourceUrl: String,
            totalSongs: Int, totalVersions: Int? = nil, artUrl: String?,
            availableCount: Int, snippetCount: Int, photo: ArtistPhoto? = nil
        ) {
            self.name = name
            self.slug = slug
            self.sourceUrl = sourceUrl
            self.totalSongs = totalSongs
            self.totalVersions = totalVersions ?? totalSongs
            self.artUrl = artUrl
            self.availableCount = availableCount
            self.snippetCount = snippetCount
            self.photo = photo
        }

        init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            name = try container.decode(String.self, forKey: .name)
            slug = try container.decode(String.self, forKey: .slug)
            sourceUrl = try container.decode(String.self, forKey: .sourceUrl)
            totalSongs = try container.decode(Int.self, forKey: .totalSongs)
            totalVersions = try container.decodeIfPresent(Int.self, forKey: .totalVersions) ?? totalSongs
            artUrl = try container.decodeIfPresent(String.self, forKey: .artUrl)
            availableCount = try container.decode(Int.self, forKey: .availableCount)
            snippetCount = try container.decode(Int.self, forKey: .snippetCount)
            photo = try container.decodeIfPresent(ArtistPhoto.self, forKey: .photo)
        }
    }

    private init() {
        load()
    }

    // MARK: - Mutations

    func saveTracker(artist: Artist) {
        let artUrl = artist.eras.first(where: { $0.artUrl != nil })?.artUrl
        let stats = Self.computeStats(eras: artist.eras)

        let entry = RecentTracker(
            name: artist.name,
            slug: artist.slug,
            sourceUrl: artist.sourceUrl ?? "",
            totalSongs: artist.computedTotalSongs,
            totalVersions: artist.computedTotalVersions,
            artUrl: artUrl,
            availableCount: stats.available,
            snippetCount: stats.snippets
        )

        #if os(macOS)
        trackers = Self.upserted(entry, into: trackers, keepPosition: true)
        #else
        trackers = Self.upserted(entry, into: trackers, keepPosition: false)
        #endif
        trackers = Self.withPhotos(trackers, from: listed)
        save()
    }

    func noteListed(_ artists: [DiscoveryArtist]) {
        listed = artists
        let updated = Self.withPhotos(trackers, from: artists)
        guard updated.map(\.photo) != trackers.map(\.photo) else { return }
        trackers = updated
        save()
    }

    func remove(_ entry: RecentTracker) {
        trackers.removeAll { $0.id == entry.id }
        save()
    }

    func savedName(forSourceUrl url: String) -> String? {
        Self.savedName(forSourceUrl: url, in: trackers)
    }

    nonisolated static func savedName(forSourceUrl url: String, in trackers: [RecentTracker]) -> String? {
        let trimmed = url.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        let key = identityKey(sourceUrl: trimmed, slug: "")
        return trackers.first { $0.id == key }?.name
    }

    // MARK: - Identity & dedup

    nonisolated static func identityKey(sourceUrl: String, slug: String) -> String {
        let trimmed = sourceUrl.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "slug:\(slug)" }
        return TrackerURLNormalizer.normalize(trimmed)
    }

    nonisolated static func deduplicated(
        _ entries: [RecentTracker], cap: Int = RecentTrackersManager.maxEntries
    ) -> [RecentTracker] {
        var seen = Set<String>()
        var result: [RecentTracker] = []
        for entry in entries {
            guard seen.insert(entry.id).inserted else { continue }
            result.append(entry)
            if result.count == cap { break }
        }
        return result
    }

    nonisolated static func upserted(
        _ entry: RecentTracker, into entries: [RecentTracker], keepPosition: Bool,
        cap: Int = RecentTrackersManager.maxEntries
    ) -> [RecentTracker] {
        var result = entries
        var entry = entry
        entry.photo = entry.photo ?? entries.first { $0.id == entry.id }?.photo
        if keepPosition, let index = result.firstIndex(where: { $0.id == entry.id }) {
            result[index] = entry
            return result
        }
        result.removeAll { $0.id == entry.id }
        result.insert(entry, at: 0)
        return Array(result.prefix(cap))
    }

    nonisolated static func withPhotos(
        _ entries: [RecentTracker], from listed: [DiscoveryArtist]
    ) -> [RecentTracker] {
        let byLink = Dictionary(
            listed.map { (identityKey(sourceUrl: $0.url, slug: ""), $0) }, uniquingKeysWith: { first, _ in first }
        )
        let byName = Dictionary(
            listed.map { (LibraryMatcher.normalize($0.name), $0) }, uniquingKeysWith: { first, _ in first }
        )
        return entries.map { entry in
            guard let match = byLink[entry.id] ?? byName[LibraryMatcher.normalize(entry.name)] else { return entry }
            var entry = entry
            entry.photo = match.photo
            return entry
        }
    }

    func clearAll() {
        trackers.removeAll()
        UserDefaults.standard.removeObject(forKey: Self.storageKey)
    }

    // MARK: - Stats helper

    private static func computeStats(eras: [Era]) -> (available: Int, snippets: Int) {
        var available = 0, snippets = 0
        for era in eras {
            let stats = ArtistViewModel.computeEraStats(era)
            available += stats.available
            snippets += stats.snippets
        }
        return (available, snippets)
    }

    // MARK: - Persistence

    private func load() {
        guard let data = UserDefaults.standard.data(forKey: Self.storageKey) else { return }
        let decoded = Self.decodeEntries(data)
        trackers = Self.deduplicated(decoded)
        if trackers.count != decoded.count {
            save()
        }
    }

    nonisolated static func decodeEntries(_ data: Data) -> [RecentTracker] {
        nonisolated struct Lossy: Decodable {
            let value: RecentTracker?
            init(from decoder: Decoder) throws { value = try? RecentTracker(from: decoder) }
        }
        return ((try? JSONDecoder().decode([Lossy].self, from: data)) ?? []).compactMap(\.value)
    }

    private func save() {
        guard let data = try? JSONEncoder().encode(trackers) else { return }
        UserDefaults.standard.set(data, forKey: Self.storageKey)
    }
}
