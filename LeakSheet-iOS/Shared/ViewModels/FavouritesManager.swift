import Foundation
import Observation
import OSLog

@MainActor
@Observable
final class FavouritesManager {
    static let shared = FavouritesManager()

    static let storageKey = "leaksheet_favourites"
    static let log = Logger(subsystem: "si.safko.LeakSheet", category: "Favourites")

    var entries: [FavouriteEntry] = [] {
        didSet {
            keyIndex = Set(entries.map(\.key))
            groupedCache = nil
        }
    }

    private var keyIndex: Set<String> = []

    var trackerUrlBySlug: [String: String] = [:] {
        didSet { identityBySlug = trackerUrlBySlug.mapValues { Self.trackerIdentity(slug: "", sourceUrl: $0) } }
    }
    @ObservationIgnored private var identityBySlug: [String: String] = [:]

    nonisolated struct FavouriteEntry: Codable, Identifiable, Sendable {
        var id: String { key }
        let key: String
        let artistSlug: String
        let artistName: String
        let sourceUrl: String?
        let eraName: String
        let eraArt: String?
        let songBaseName: String
        let songVersionCount: Int
        let badge: String?
        let addedAt: Date
        let primaryVersion: SongVersion?
        let primaryVersionName: String?
        let primaryVersionTag: String?
        let links: [String]?
        let quality: String?
        let availableLength: String?
        let notes: String?
        let trackLength: String?
        let leakDate: String?

        var toSongVersion: SongVersion? {
            if let primary = primaryVersion { return primary }
            guard let name = primaryVersionName else { return nil }
            return SongVersion(
                name: name,
                versionTag: primaryVersionTag,
                badge: badge,
                notes: notes,
                trackLength: trackLength,
                leakDate: leakDate,
                availableLength: availableLength,
                quality: quality,
                links: links
            )
        }

        var trackerIdentity: String {
            FavouritesManager.trackerIdentity(slug: artistSlug, sourceUrl: sourceUrl)
        }

        func rekeyed(to newKey: String, baseName: String, sourceUrl: String? = nil) -> FavouriteEntry {
            FavouriteEntry(
                key: newKey, artistSlug: artistSlug, artistName: artistName,
                sourceUrl: sourceUrl ?? self.sourceUrl, eraName: eraName, eraArt: eraArt,
                songBaseName: baseName, songVersionCount: songVersionCount,
                badge: badge, addedAt: addedAt, primaryVersion: primaryVersion,
                primaryVersionName: primaryVersionName, primaryVersionTag: primaryVersionTag,
                links: links, quality: quality, availableLength: availableLength,
                notes: notes, trackLength: trackLength, leakDate: leakDate
            )
        }

        var toDescriptionPayload: SongDetailPayload? {
            guard let version = toSongVersion else { return nil }
            return SongDetailPayload(
                song: nil,
                version: version,
                artistName: artistName,
                artistSlug: artistSlug,
                eraName: eraName,
                eraArt: eraArt
            )
        }
    }

    private init() {
        load()
    }

    @ObservationIgnored var groupedCache: [GroupedArtist]?
    @ObservationIgnored var unread = false

    // MARK: - Key

    nonisolated static func trackerIdentity(slug: String, sourceUrl: String?) -> String {
        guard let sourceUrl, !sourceUrl.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return slug }
        return TrackerURLNormalizer.normalize(sourceUrl)
    }

    private func identity(forSlug slug: String) -> String {
        identityBySlug[slug] ?? slug
    }

    func noteTracker(slug: String, sourceUrl: String?) {
        guard let sourceUrl, !sourceUrl.isEmpty, trackerUrlBySlug[slug] != sourceUrl else { return }
        trackerUrlBySlug[slug] = sourceUrl
        let adopted = Self.adoptingTracker(entries, slug: slug, sourceUrl: sourceUrl)
        if adopted.map(\.key) != entries.map(\.key) {
            entries = adopted
            save()
        }
    }

    static func key(
        artistSlug: String, eraName: String, baseName: String,
        discriminator: String? = nil
    ) -> String {
        let base = "\(artistSlug)::\(eraName)::\(baseName)".lowercased()
        guard Song.isPlaceholderName(baseName),
              let discriminator, !discriminator.isEmpty
        else { return base }
        return "\(base)::\(discriminator)"
    }

    static func discriminator(for song: Song) -> String? { discriminator(for: song.keyVersion) }

    static func discriminator(for version: SongVersion?) -> String? { version?.discriminator }

    static func favouriteKeys(for song: Song, identity: String, eraName: String) -> [String] {
        let discriminators = favouriteDiscriminators(for: song)
        var seen = Set<String>()
        return discriminators
            .map { key(artistSlug: identity, eraName: eraName, baseName: song.baseName, discriminator: $0) }
            .filter { seen.insert($0).inserted }
    }

    static func removingMatches(_ entries: [FavouriteEntry], keys: [String]) -> [FavouriteEntry]? {
        let wanted = Set(keys)
        let kept = entries.filter { !wanted.contains($0.key) }
        return kept.count == entries.count ? nil : kept
    }

    static func favouriteDiscriminators(for song: Song) -> [String?] {
        guard song.isPlaceholder else { return [nil] }
        var seen = Set<String?>()
        return ([song.keyVersion] + song.allVersions).map { discriminator(for: $0) }.filter { seen.insert($0).inserted }
    }

    static func favouriteKeys(
        forVersion version: SongVersion, siblings: [String?]?, baseName owning: String? = nil,
        identity: String, eraName: String
    ) -> [String] {
        let baseName = owning ?? version.derivedBaseName
        let discriminators = Song.isPlaceholderName(baseName) ? (siblings ?? [discriminator(for: version)]) : [nil]
        var seen = Set<String>()
        return discriminators
            .map { key(artistSlug: identity, eraName: eraName, baseName: baseName, discriminator: $0) }
            .filter { seen.insert($0).inserted }
    }

    func noteSongs(_ resolver: SongResolver, of artist: Artist) {
        resolvers[artist.slug.lowercased()] = resolver
        let migrated = Self.migrating(
            entries, with: resolver, identity: identity(forSlug: artist.slug)
        )
        if migrated.map(\.key) != entries.map(\.key) {
            entries = migrated
            save()
        }
    }

    @ObservationIgnored private var resolvers: [String: SongResolver] = [:]

    func displayName(of version: SongVersion, artistSlug: String, eraName: String) -> String {
        owner(of: version, artistSlug: artistSlug, eraName: eraName)?.baseName ?? version.derivedBaseName
    }

    private func owner(of version: SongVersion, artistSlug: String, eraName: String) -> SongResolver.Owner? {
        resolvers[artistSlug.lowercased()]?.owners[version.ownerKey(era: eraName)]
    }

    // MARK: - Queries

    func isFavourited(
        artistSlug: String, eraName: String, baseName: String,
        discriminator: String? = nil
    ) -> Bool {
        keyIndex.contains(Self.key(
            artistSlug: identity(forSlug: artistSlug), eraName: eraName,
            baseName: baseName, discriminator: discriminator
        ))
    }

    func isFavourited(song: Song, artistSlug: String, eraName: String) -> Bool {
        Self.favouriteKeys(for: song, identity: identity(forSlug: artistSlug), eraName: eraName)
            .contains { keyIndex.contains($0) }
    }

    func isFavouritedByVersion(_ version: SongVersion, artistSlug: String, eraName: String) -> Bool {
        let owner = owner(of: version, artistSlug: artistSlug, eraName: eraName)
        return Self.favouriteKeys(
            forVersion: version, siblings: owner?.discriminators, baseName: owner?.baseName,
            identity: identity(forSlug: artistSlug), eraName: eraName
        ).contains { keyIndex.contains($0) }
    }

    // MARK: - Mutations

    @discardableResult
    func toggle(
        song: Song,
        artistSlug: String,
        artistName: String,
        sourceUrl: String?,
        eraName: String,
        eraArt: String?
    ) -> Bool {
        toggleEntry(
            baseName: song.baseName,
            versionCount: song.versions.count,
            badge: song.computedBadge?.rawValue,
            primaryVersion: song.keyVersion,
            artistSlug: artistSlug, artistName: artistName, sourceUrl: sourceUrl,
            eraName: eraName, eraArt: eraArt,
            matchingKeys: { Self.favouriteKeys(for: song, identity: $0, eraName: eraName) }
        )
    }

    @discardableResult
    func toggleFromVersion(
        version: SongVersion,
        artistSlug: String,
        artistName: String,
        sourceUrl: String?,
        eraName: String,
        eraArt: String?
    ) -> Bool {
        let owner = owner(of: version, artistSlug: artistSlug, eraName: eraName)
        let baseName = owner?.baseName ?? version.derivedBaseName
        return toggleEntry(
            baseName: baseName,
            versionCount: 1,
            badge: version.badge,
            primaryVersion: version,
            artistSlug: artistSlug, artistName: artistName, sourceUrl: sourceUrl,
            eraName: eraName, eraArt: eraArt,
            matchingKeys: {
                Self.favouriteKeys(
                    forVersion: version, siblings: owner?.discriminators, baseName: baseName,
                    identity: $0, eraName: eraName
                )
            }
        )
    }

    nonisolated static func resolvedSourceUrl(
        _ given: String?, artistSlug: String, recents: [RecentTrackersManager.RecentTracker]
    ) -> String? {
        if let given, !given.isEmpty { return given }
        let matches = recents.filter { $0.slug == artistSlug && !$0.sourceUrl.isEmpty }
        return matches.count == 1 ? matches[0].sourceUrl : nil
    }

    @discardableResult
    private func toggleEntry(
        baseName: String, versionCount: Int, badge: String?,
        primaryVersion: SongVersion?, artistSlug: String, artistName: String,
        sourceUrl: String?, eraName: String, eraArt: String?, matchingKeys: (String) -> [String]
    ) -> Bool {
        let resolvedUrl = Self.resolvedSourceUrl(
            sourceUrl ?? trackerUrlBySlug[artistSlug], artistSlug: artistSlug,
            recents: RecentTrackersManager.shared.trackers
        )
        if let resolvedUrl { trackerUrlBySlug[artistSlug] = resolvedUrl }
        let matching = matchingKeys(Self.trackerIdentity(slug: artistSlug, sourceUrl: resolvedUrl))
        let entryKey = matching.first ?? Self.key(
            artistSlug: Self.trackerIdentity(slug: artistSlug, sourceUrl: resolvedUrl),
            eraName: eraName, baseName: baseName
        )
        if let remaining = Self.removingMatches(entries, keys: matching) {
            entries = remaining
            save()
            return false
        } else {
            let entry = FavouriteEntry(
                key: entryKey,
                artistSlug: artistSlug,
                artistName: artistName,
                sourceUrl: resolvedUrl,
                eraName: eraName,
                eraArt: eraArt,
                songBaseName: baseName,
                songVersionCount: versionCount,
                badge: badge,
                addedAt: Date(),
                primaryVersion: primaryVersion,
                primaryVersionName: nil,
                primaryVersionTag: nil,
                links: nil,
                quality: nil,
                availableLength: nil,
                notes: nil,
                trackLength: nil,
                leakDate: nil
            )
            entries.insert(entry, at: 0)
            save()
            return true
        }
    }

    func remove(key: String) {
        entries.removeAll { $0.key == key }
        save()
    }

    func clearAll() {
        entries.removeAll()
        save()
    }

    var saveTask: Task<Void, Never>?

}
