import Foundation
import Observation
import OSLog

/// Manages favourited songs, persisted as a JSON file.
/// Composite key: "tracker::eraName::baseName", the tracker being its normalized URL when
/// known and the artist slug otherwise: DECISIONS.md::FavouritesManager.swift::tracker-key
@MainActor
@Observable
final class FavouritesManager {
    static let shared = FavouritesManager()

    static let storageKey = "leaksheet_favourites"
    static let log = Logger(subsystem: "si.safko.LeakSheet", category: "Favourites")

    var entries: [FavouriteEntry] = [] {
        didSet {
            keyIndex = Set(entries.map(\.key))
            // Invalidated here rather than at each mutation, so no write path can miss it.
            groupedCache = nil
        }
    }

    /// `entries` keys, for O(1) `isFavourited` during scroll.
    private var keyIndex: Set<String> = []

    /// Tracker URL per slug: views ask by slug, keys are built from the URL.
    var trackerUrlBySlug: [String: String] = [:] {
        didSet { identityBySlug = trackerUrlBySlug.mapValues { Self.trackerIdentity(slug: "", sourceUrl: $0) } }
    }
    /// `trackerUrlBySlug` normalized once, not per row per scroll frame.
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
        // Full version snapshot, so the description sheet renders complete metadata.
        // Optional so entries persisted before this field existed still decode.
        let primaryVersion: SongVersion?
        // Legacy flat fields kept for backward compatibility with entries
        // written before `primaryVersion` was added. New writes leave them nil.
        let primaryVersionName: String?
        let primaryVersionTag: String?
        let links: [String]?
        let quality: String?
        let availableLength: String?
        let notes: String?
        let trackLength: String?
        let leakDate: String?

        /// Reconstruct a SongVersion for playback / description display.
        /// Prefers the full stored snapshot; falls back to the legacy flat
        /// fields for entries written before the snapshot field existed.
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

        /// The tracker part of this entry's key.
        var trackerIdentity: String {
            FavouritesManager.trackerIdentity(slug: artistSlug, sourceUrl: sourceUrl)
        }

        /// Copy with a new key/base name — see `migratingVersionTags`.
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

    // MARK: - Key

    /// The tracker part of a key: the normalized URL, so one tracker keeps its favourites
    /// when its slug changes and two trackers sharing a slug keep theirs apart.
    nonisolated static func trackerIdentity(slug: String, sourceUrl: String?) -> String {
        guard let sourceUrl, !sourceUrl.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return slug }
        return TrackerURLNormalizer.normalize(sourceUrl)
    }

    /// The identity for a slug a view asks about: the tracker last opened under it.
    private func identity(forSlug slug: String) -> String {
        identityBySlug[slug] ?? slug
    }

    /// Called when a tracker loads: later queries by its slug mean this tracker, and
    /// favourites saved under the slug without a URL become its own.
    func noteTracker(slug: String, sourceUrl: String?) {
        guard let sourceUrl, !sourceUrl.isEmpty, trackerUrlBySlug[slug] != sourceUrl else { return }
        trackerUrlBySlug[slug] = sourceUrl
        let adopted = Self.adoptingTracker(entries, slug: slug, sourceUrl: sourceUrl)
        if adopted.map(\.key) != entries.map(\.key) {
            entries = adopted
            save()
        }
    }

    /// Favourite identity: tracker + era + song name, lower-cased (the parser groups
    /// names that differ only in case). `artistSlug` takes a `trackerIdentity`.
    ///
    /// A placeholder name ("???") identifies nothing, so placeholders ALONE also carry
    /// the file link, the same discriminator the now-playing indicator uses.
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

    /// What tells two rows with the same placeholder name apart: the file link, else (for a
    /// link-less row) its OG filename or notes: DECISIONS.md::FavouritesManager.swift::linkless-discriminator.
    static func discriminator(for version: SongVersion?) -> String? {
        guard let version else { return nil }
        if let link = version.links?.first, !link.isEmpty { return link }
        if let og = version.allOgFilenames.first { return "og:" + og }
        if let notes = version.notes?.trimmingCharacters(in: .whitespacesAndNewlines), !notes.isEmpty {
            return "notes:" + notes
        }
        return nil
    }

    /// Every key a favourite of *song* may be stored under. A placeholder song matches the key of
    /// ANY of its versions, so a refresh that reorders versions or adds a better one keeps the heart.
    static func favouriteKeys(for song: Song, identity: String, eraName: String) -> [String] {
        let discriminators = favouriteDiscriminators(for: song)
        var seen = Set<String>()
        return discriminators
            .map { key(artistSlug: identity, eraName: eraName, baseName: song.baseName, discriminator: $0) }
            .filter { seen.insert($0).inserted }
    }

    /// `entries` without those stored under `keys`; nil when none was, so the caller adds instead.
    static func removingMatches(_ entries: [FavouriteEntry], keys: [String]) -> [FavouriteEntry]? {
        let wanted = Set(keys)
        let kept = entries.filter { !wanted.contains($0.key) }
        return kept.count == entries.count ? nil : kept
    }

    /// The discriminators of a song's favourite keys: every version's for a placeholder (the key
    /// version's first), none for a titled song, whose key is plain.
    static func favouriteDiscriminators(for song: Song) -> [String?] {
        guard song.isPlaceholder else { return [nil] }
        var seen = Set<String?>()
        return ([song.keyVersion] + song.allVersions).map { discriminator(for: $0) }.filter { seen.insert($0).inserted }
    }

    /// The keys a favourite of the song owning *version* may be stored under. `siblings` is the
    /// owning placeholder song's discriminators (`placeholderGroups`); without them the version
    /// stands alone. The first key is the one a new save uses.
    static func favouriteKeys(
        forVersion version: SongVersion, siblings: [String?]?, identity: String, eraName: String
    ) -> [String] {
        let baseName = version.derivedBaseName
        let discriminators = Song.isPlaceholderName(baseName) ? (siblings ?? [discriminator(for: version)]) : [nil]
        var seen = Set<String>()
        return discriminators
            .map { key(artistSlug: identity, eraName: eraName, baseName: baseName, discriminator: $0) }
            .filter { seen.insert($0).inserted }
    }

    /// "slug::era::discriminator" of every placeholder version → its song's discriminators, so a
    /// bare version (player, details sheet) finds the song it belongs to.
    static func placeholderGroups(in artist: Artist) -> [String: [String?]] {
        var groups: [String: [String?]] = [:]
        for era in artist.eras {
            for song in era.allSongs where song.isPlaceholder {
                let group = favouriteDiscriminators(for: song)
                for case let disc? in group { groups[groupKey(artist.slug, era.name, disc)] = group }
            }
        }
        return groups
    }

    private static func groupKey(_ slug: String, _ era: String, _ disc: String) -> String {
        "\(slug)::\(era)::\(disc)".lowercased()
    }

    /// Called when a tracker loads, beside `noteTracker`.
    func noteSongs(of artist: Artist) {
        let fresh = Self.placeholderGroups(in: artist)
        let prefix = "\(artist.slug)::".lowercased()
        placeholderGroups = placeholderGroups.filter { !$0.key.hasPrefix(prefix) }.merging(fresh) { $1 }
    }

    @ObservationIgnored private var placeholderGroups: [String: [String?]] = [:]

    private func siblings(of version: SongVersion, artistSlug: String, eraName: String) -> [String?]? {
        guard let disc = Self.discriminator(for: version) else { return nil }
        return placeholderGroups[Self.groupKey(artistSlug, eraName, disc)]
    }

    // MARK: - Queries

    func isFavourited(
        artistSlug: String, eraName: String, baseName: String,
        discriminator: String? = nil
    ) -> Bool {
        // Set, not `entries.contains { }`: this runs once per visible row on
        // every scroll frame, against an array that grows with the library.
        keyIndex.contains(Self.key(
            artistSlug: identity(forSlug: artistSlug), eraName: eraName,
            baseName: baseName, discriminator: discriminator
        ))
    }

    /// Whether *song* is favourited — the row-level query. Carries the song so
    /// a placeholder title can be told apart from its namesakes.
    func isFavourited(song: Song, artistSlug: String, eraName: String) -> Bool {
        Self.favouriteKeys(for: song, identity: identity(forSlug: artistSlug), eraName: eraName)
            .contains { keyIndex.contains($0) }
    }

    /// Whether the song owning *version* is favourited: for a placeholder, through any of its versions.
    func isFavouritedByVersion(_ version: SongVersion, artistSlug: String, eraName: String) -> Bool {
        Self.favouriteKeys(
            forVersion: version, siblings: siblings(of: version, artistSlug: artistSlug, eraName: eraName),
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
            // The version the key was built from: migration derives the same key from it.
            primaryVersion: song.keyVersion,
            artistSlug: artistSlug, artistName: artistName, sourceUrl: sourceUrl,
            eraName: eraName, eraArt: eraArt,
            matchingKeys: { Self.favouriteKeys(for: song, identity: $0, eraName: eraName) }
        )
    }

    /// Toggle favourite from a single version (e.g. from description sheet or now playing).
    /// Derives `baseName` by stripping the version tag suffix from the version name.
    @discardableResult
    func toggleFromVersion(
        version: SongVersion,
        artistSlug: String,
        artistName: String,
        sourceUrl: String?,
        eraName: String,
        eraArt: String?
    ) -> Bool {
        toggleEntry(
            baseName: version.derivedBaseName,
            versionCount: 1,
            badge: version.badge,
            primaryVersion: version,
            artistSlug: artistSlug, artistName: artistName, sourceUrl: sourceUrl,
            eraName: eraName, eraArt: eraArt,
            matchingKeys: { [siblings = siblings(of: version, artistSlug: artistSlug, eraName: eraName)] in
                Self.favouriteKeys(forVersion: version, siblings: siblings, identity: $0, eraName: eraName)
            }
        )
    }

    /// The player and details sheet don't carry the tracker URL; Recents knows it by slug.
    nonisolated static func resolvedSourceUrl(
        _ given: String?, artistSlug: String, recents: [RecentTrackersManager.RecentTracker]
    ) -> String? {
        if let given, !given.isEmpty { return given }
        // Two trackers can share a slug (alt trackers); guessing would store the wrong one.
        let matches = recents.filter { $0.slug == artistSlug && !$0.sourceUrl.isEmpty }
        return matches.count == 1 ? matches[0].sourceUrl : nil
    }

    @discardableResult
    private func toggleEntry(
        baseName: String, versionCount: Int, badge: String?,
        primaryVersion: SongVersion?, artistSlug: String, artistName: String,
        sourceUrl: String?, eraName: String, eraArt: String?, matchingKeys: (String) -> [String]
    ) -> Bool {
        // Removal needs no URL: the slug already resolves to the tracker it was saved under.
        let resolvedUrl = Self.resolvedSourceUrl(
            sourceUrl ?? trackerUrlBySlug[artistSlug], artistSlug: artistSlug,
            recents: RecentTrackersManager.shared.trackers
        )
        if let resolvedUrl { trackerUrlBySlug[artistSlug] = resolvedUrl }
        // The song owning the version matches the key of any of its versions, so a tap never
        // adds a second entry; a new save takes the first key (the key version's).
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
