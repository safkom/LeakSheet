import Foundation
import Observation
import OSLog

extension FavouritesManager {
    // MARK: - Grouped cache

    typealias GroupedArtist = (
        artistName: String,
        artistSlug: String,
        sourceUrl: String?,
        eras: [(eraName: String, eraArt: String?, entries: [FavouriteEntry])]
    )

    var groupedByArtist: [GroupedArtist] {
        let current = entries
        if let cached = groupedCache { return cached }
        let result = Self.grouped(from: current)
        groupedCache = result
        return result
    }

    static func grouped(from entries: [FavouriteEntry]) -> [GroupedArtist] {
        struct EraBucket {
            let art: String?
            var entries: [FavouriteEntry] = []
            var newest: Date = .distantPast
        }
        struct ArtistBucket {
            let name: String
            let slug: String
            let url: String?
            var eraOrder: [String] = []
            var eras: [String: EraBucket] = [:]
            var newest: Date = .distantPast
        }

        var order: [String] = []
        var buckets: [String: ArtistBucket] = [:]
        for entry in entries {
            if buckets[entry.artistSlug] == nil {
                buckets[entry.artistSlug] = ArtistBucket(
                    name: entry.artistName, slug: entry.artistSlug, url: entry.sourceUrl
                )
                order.append(entry.artistSlug)
            }
            guard var artist = buckets[entry.artistSlug] else { continue }
            var era = artist.eras[entry.eraName] ?? {
                artist.eraOrder.append(entry.eraName)
                return EraBucket(art: entry.eraArt)
            }()
            era.entries.append(entry)
            era.newest = max(era.newest, entry.addedAt)
            artist.eras[entry.eraName] = era
            artist.newest = max(artist.newest, entry.addedAt)
            buckets[entry.artistSlug] = artist
        }

        return order
            .compactMap { buckets[$0] }
            .sorted { $0.newest > $1.newest }
            .map { artist in
                let eras = artist.eraOrder
                    .compactMap { name in artist.eras[name].map { (name, $0) } }
                    .sorted { $0.1.newest > $1.1.newest }
                    .map { (eraName: $0.0, eraArt: $0.1.art, entries: $0.1.entries) }
                return (artistName: artist.name, artistSlug: artist.slug, sourceUrl: artist.url, eras: eras)
            }
    }

    // MARK: - Persistence (file-backed JSON at Library/Application Support/leaksheet/)

    private static let appSupportDir: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("leaksheet", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()

    private static let storageFile: URL = appSupportDir.appendingPathComponent("favourites.json")

    func load() {
        if let legacyData = UserDefaults.standard.data(forKey: Self.storageKey),
           let migrated = try? JSONDecoder().decode([FavouriteEntry].self, from: legacyData) {
            entries = Self.migratingAll(migrated)
            trackerUrlBySlug = Self.trackerUrls(bySlugIn: entries)
            if let data = try? JSONEncoder().encode(entries),
               (try? data.write(to: Self.storageFile, options: .atomic)) != nil {
                UserDefaults.standard.removeObject(forKey: Self.storageKey)
            }
            return
        }

        let data: Data
        switch StoredFile.read(Self.storageFile, name: "favourites") {
        case .missing: return
        case .unreadable:
            unread = true
            return
        case .data(let stored): data = stored
        }
        do {
            let (stored, dropped) = try Self.decodeStored(data)
            if dropped > 0 {
                Telemetry.report("Skipped \(dropped) unreadable favourites", category: "Storage")
                try? FileManager.default.copyItem(at: Self.storageFile, to: StoredFile.asideURL(for: Self.storageFile))
            }
            let migrated = Self.migratingAll(stored)
            entries = migrated
            trackerUrlBySlug = Self.trackerUrls(bySlugIn: migrated)
            if migrated.map(\.key) != stored.map(\.key) {
                if dropped == 0 {
                    try? FileManager.default.copyItem(
                        at: Self.storageFile, to: StoredFile.asideURL(for: Self.storageFile)
                    )
                }
                save()
            }
        } catch {
            Telemetry.report("Failed to decode favourites (\(data.count) bytes): \(error)", category: "Storage")
            StoredFile.setAside(Self.storageFile)
            entries = []
        }
    }

    private static func migratingAll(_ stored: [FavouriteEntry]) -> [FavouriteEntry] {
        migratingTrackerKeys(
            migratingKeyCase(migratingPlaceholderKeys(migratingVersionTags(stored))),
            recents: RecentTrackersManager.shared.trackers
        )
    }

    static func migratingTrackerKeys(
        _ stored: [FavouriteEntry], recents: [RecentTrackersManager.RecentTracker]
    ) -> [FavouriteEntry] {
        var seen = Set<String>()
        return stored.compactMap { entry in
            let url = resolvedSourceUrl(entry.sourceUrl, artistSlug: entry.artistSlug, recents: recents)
            let rekeyed = rekeying(entry, toTrackerUrl: url)
            return seen.insert(rekeyed.key).inserted ? rekeyed : nil
        }
    }

    static func adoptingTracker(_ entries: [FavouriteEntry], slug: String, sourceUrl: String) -> [FavouriteEntry] {
        var seen = Set(entries.map(\.key))
        return entries.map { entry in
            guard entry.artistSlug == slug, (entry.sourceUrl ?? "").isEmpty else { return entry }
            let rekeyed = rekeying(entry, toTrackerUrl: sourceUrl)
            return seen.insert(rekeyed.key).inserted ? rekeyed : entry
        }
    }

    private static func rekeying(_ entry: FavouriteEntry, toTrackerUrl url: String?) -> FavouriteEntry {
        let slugPrefix = entry.artistSlug.lowercased() + "::"
        let identity = trackerIdentity(slug: entry.artistSlug, sourceUrl: url).lowercased()
        guard let url, !url.isEmpty, entry.key.hasPrefix(slugPrefix), identity != entry.artistSlug.lowercased()
        else { return entry }
        return entry.rekeyed(
            to: identity + "::" + entry.key.dropFirst(slugPrefix.count),
            baseName: entry.songBaseName, sourceUrl: url
        )
    }

    static func trackerUrls(bySlugIn entries: [FavouriteEntry]) -> [String: String] {
        var urls: [String: Set<String>] = [:]
        for entry in entries {
            guard let url = entry.sourceUrl, !url.isEmpty else { continue }
            urls[entry.artistSlug, default: []].insert(url)
        }
        return urls.compactMapValues { $0.count == 1 ? $0.first : nil }
    }

    nonisolated static func decodeStored(_ data: Data) throws -> (entries: [FavouriteEntry], dropped: Int) {
        struct Lossy: Decodable {
            let entry: FavouriteEntry?
            init(from decoder: Decoder) throws { entry = try? FavouriteEntry(from: decoder) }
        }
        let all = try JSONDecoder().decode([Lossy].self, from: data)
        let kept = all.compactMap(\.entry)
        return (kept, all.count - kept.count)
    }

    static func migratingKeyCase(_ stored: [FavouriteEntry]) -> [FavouriteEntry] {
        var seen = Set<String>()
        return stored.compactMap { entry in
            let parts = entry.key.components(separatedBy: "::")
            let newKey = (parts.prefix(3).map { $0.lowercased() } + parts.dropFirst(3)).joined(separator: "::")
            guard seen.insert(newKey).inserted else { return nil }
            return newKey == entry.key ? entry : entry.rekeyed(to: newKey, baseName: entry.songBaseName)
        }
    }

    private static let orphanedTagRE = try? NSRegularExpression(
        pattern: #"\s*\[(?:Demo(?:\s+\d+)?|OG File|Master File|Instrumental|Rough Mix|"#
            + #"Final(?:\s+Mix)?(?:\s+\d+)?|Remix|Mix [A-Z]|Live)\]\s*$"#,
        options: [.caseInsensitive]
    )

    static func migratingPlaceholderKeys(_ stored: [FavouriteEntry]) -> [FavouriteEntry] {
        var seen = Set(stored.map(\.key))
        return stored.map { entry in
            guard Song.isPlaceholderName(entry.songBaseName),
                  let discriminator = discriminator(for: entry.primaryVersion)
            else { return entry }
            let newKey = key(
                artistSlug: entry.trackerIdentity, eraName: entry.eraName,
                baseName: entry.songBaseName, discriminator: discriminator
            )
            guard newKey != entry.key, !seen.contains(newKey) else { return entry }
            seen.insert(newKey)
            return entry.rekeyed(to: newKey, baseName: entry.songBaseName)
        }
    }

    static func migrating(_ stored: [FavouriteEntry], with resolver: SongResolver, identity: String) -> [FavouriteEntry] {
        let tracker = identity.lowercased()
        guard stored.contains(where: { $0.trackerIdentity.lowercased() == tracker }) else { return stored }
        let current = resolver.favouriteKeys(identity: tracker)
        var seen = Set(stored.map(\.key))
        return stored.compactMap { entry in
            guard entry.trackerIdentity.lowercased() == tracker, !current.contains(entry.key),
                  let song = resolver.song(
                      era: entry.eraName, name: entry.songBaseName,
                      discriminators: entry.toSongVersion.map(SongResolver.discriminators(of:)) ?? []
                  ),
                  let newKey = favouriteKeys(for: song, identity: tracker, eraName: entry.eraName).first
            else { return entry }
            guard seen.insert(newKey).inserted else { return nil }
            return entry.rekeyed(to: newKey, baseName: song.baseName)
        }
    }

    static func migratingVersionTags(_ stored: [FavouriteEntry]) -> [FavouriteEntry] {
        guard let regex = orphanedTagRE else { return stored }
        var seen = Set(stored.map(\.key))
        return stored.map { entry in
            let name = entry.songBaseName
            let range = NSRange(name.startIndex..., in: name)
            guard let match = regex.firstMatch(in: name, range: range), match.range.location > 0,
                  let swiftRange = Range(match.range, in: name)
            else { return entry }
            let stripped = String(name[name.startIndex..<swiftRange.lowerBound])
            let newKey = key(artistSlug: entry.trackerIdentity, eraName: entry.eraName, baseName: stripped)
            guard !seen.contains(newKey) else { return entry }
            seen.insert(newKey)
            return entry.rekeyed(to: newKey, baseName: stripped)
        }
    }

    func reloadIfUnread() {
        guard unread else { return }
        unread = false
        load()
        guard unread else { return }
        unread = false
        StoredFile.setAside(Self.storageFile)
    }

    func save() {
        guard !unread else { return }
        let snapshot = entries
        let file = Self.storageFile
        let logger = Self.log
        saveTask?.cancel()
        saveTask = Task {
            try? await Task.sleep(for: .milliseconds(150))
            if Task.isCancelled { return }
            await Self.persist(snapshot, to: file, logger: logger)
        }
    }

    func flush() async {
        let inFlight = saveTask
        saveTask = nil
        inFlight?.cancel()
        await inFlight?.value
        guard !unread else { return }
        await Self.persist(entries, to: Self.storageFile, logger: Self.log)
    }

    @concurrent
    private nonisolated static func persist(
        _ entries: [FavouriteEntry], to file: URL, logger: Logger
    ) async {
        do {
            let data = try JSONEncoder().encode(entries)
            try data.write(to: file, options: .atomic)
        } catch {
            logger.error("Failed to save favourites: \(error.localizedDescription, privacy: .public)")
        }
    }
}
