import Foundation
import Observation
import OSLog

/// Plays per song version and the recently played list, persisted as a JSON file.
/// Local only: nothing leaves the device.
@MainActor
@Observable
final class ListeningHistory {
    static let shared = ListeningHistory(fileURL: storageFile, defaults: .standard)

    static let enabledKey = "leaksheet_history_enabled"
    static let recentLimit = 30

    private static let log = Logger(subsystem: "si.safko.LeakSheet", category: "History")

    nonisolated struct Tally: Codable, Sendable, Equatable {
        var count: Int
        var last: Date
    }

    nonisolated struct RecentPlay: Codable, Identifiable, Sendable {
        /// artistSlug + version key: the same version under two artists is two rows.
        let id: String
        let artistSlug: String
        let artistName: String
        let eraName: String
        let eraArt: String?
        /// Full snapshot, so Landing can play it without loading the tracker.
        let version: SongVersion
    }

    nonisolated struct Snapshot: Codable, Sendable {
        var plays: [String: [String: Tally]]
        var recent: [RecentPlay]

        init(plays: [String: [String: Tally]], recent: [RecentPlay]) {
            self.plays = plays
            self.recent = recent
        }

        /// `recent` embeds whole versions: one that no longer decodes must not cost every play count.
        init(from decoder: Decoder) throws {
            struct Lossy: Decodable {
                let play: RecentPlay?
                init(from decoder: Decoder) throws { play = try? RecentPlay(from: decoder) }
            }
            let container = try decoder.container(keyedBy: CodingKeys.self)
            plays = try container.decode([String: [String: Tally]].self, forKey: .plays)
            recent = (try? container.decode([Lossy].self, forKey: .recent))?.compactMap(\.play) ?? []
        }
    }

    /// artistSlug → version key → tally.
    private(set) var plays: [String: [String: Tally]] = [:]
    /// Newest first, capped at `recentLimit`.
    private(set) var recent: [RecentPlay] = []

    @ObservationIgnored private let fileURL: URL
    @ObservationIgnored private let defaults: UserDefaults
    @ObservationIgnored private var saveTask: Task<Void, Never>?

    /// Unset means on: history is recorded until the user switches it off.
    var isEnabled: Bool {
        defaults.object(forKey: Self.enabledKey) as? Bool ?? true
    }

    init(fileURL: URL, defaults: UserDefaults) {
        self.fileURL = fileURL
        self.defaults = defaults
        load()
    }

    // MARK: - Key

    /// Era, name and tag identify a version. A placeholder name also needs the file link,
    /// or two different "???" tracks in one era would share a row.
    static func versionKey(eraName: String, version: SongVersion) -> String {
        let name = version.derivedBaseName
        let base = "\(eraName)::\(Song.nameKey(name))::\(version.versionTag ?? "")".lowercased()
        guard Song.isPlaceholderName(name),
              let discriminator = FavouritesManager.discriminator(for: version),
              !discriminator.isEmpty
        else { return base }
        return "\(base)::\(discriminator)"
    }

    /// The key before descriptive tags joined the name and link-less placeholders took an OG
    /// filename or notes discriminator: DECISIONS.md::ListeningHistory.swift::key-migration.
    /// ponytail: delete with `migrating` once no install predates the change.
    private static func legacyVersionKey(eraName: String, version: SongVersion) -> String {
        var name = version.name.trimmingCharacters(in: .whitespaces)
        if let tag = version.versionTag, name.lowercased().hasSuffix(" [\(tag)]".lowercased()) {
            name = String(name.dropLast(tag.count + 3)).trimmingCharacters(in: .whitespaces)
        }
        let base = "\(eraName)::\(Song.nameKey(name))::\(version.versionTag ?? "")".lowercased()
        guard Song.isPlaceholderName(name), let link = version.links?.first, !link.isEmpty else { return base }
        return "\(base)::\(link)"
    }

    /// "era::name::tag" gains the descriptive tags in its name part, as `derivedBaseName` now
    /// writes them. A key of any other shape, or one already carrying them, comes back as is.
    private static func upgradedKey(_ key: String) -> String {
        let parts = key.components(separatedBy: "::")
        guard parts.count == 3, !Song.isPlaceholderName(parts[1]) else { return key }
        let tags = parts[2].components(separatedBy: ", ").map { $0.lowercased() }
        let descriptive = Set(tags).intersection(SongVersion.descriptiveTags.map { $0.lowercased() }).sorted()
        let missing = descriptive.filter { !parts[1].contains("[\($0)]") }
        guard !missing.isEmpty else { return key }
        return [parts[0], ([parts[1]] + missing.map { "[\($0)]" }).joined(separator: " "), parts[2]]
            .joined(separator: "::")
    }

    /// Re-keys stored history onto the current key shape, so heard marks and tallies survive.
    /// Idempotent: a key already in the new shape maps to itself, and a tally never overwrites
    /// one already under the new key.
    static func migrating(_ snapshot: Snapshot) -> Snapshot {
        var plays: [String: [String: Tally]] = [:]
        for (slug, tallies) in snapshot.plays {
            for (key, tally) in tallies {
                let new = upgradedKey(key)
                if let existing = plays[slug]?[new] {
                    plays[slug, default: [:]][new] = Tally(count: existing.count + tally.count, last: max(existing.last, tally.last))
                } else {
                    plays[slug, default: [:]][new] = tally
                }
            }
        }
        var recent = snapshot.recent
        // How many recent rows still sit on each key: a shared key is claimed only when one does.
        var claims: [String: Int] = [:]
        for entry in recent { claims[entry.id, default: 0] += 1 }
        for index in recent.indices {
            let entry = recent[index]
            let oldId = "\(entry.artistSlug)::"
            var key = entry.id.hasPrefix(oldId) ? String(entry.id.dropFirst(oldId.count)) : nil
            if let current = key { key = upgradedKey(current) }
            let new = versionKey(eraName: entry.eraName, version: entry.version)
            let legacy = legacyVersionKey(eraName: entry.eraName, version: entry.version)
            // A link-less placeholder's old key was shared by its siblings: copy it only when a
            // single recent row claims it, never invent plays for a guess.
            if let current = key, current == legacy, legacy != new, claims[entry.id] == 1, let tally = plays[entry.artistSlug]?[legacy],
               plays[entry.artistSlug]?[new] == nil {
                plays[entry.artistSlug, default: [:]][new] = tally
                key = new
            }
            if let final = key, "\(oldId)\(final)" != entry.id {
                recent[index] = RecentPlay(
                    id: "\(oldId)\(final)", artistSlug: entry.artistSlug, artistName: entry.artistName,
                    eraName: entry.eraName, eraArt: entry.eraArt, version: entry.version
                )
            }
        }
        return Snapshot(plays: plays, recent: recent)
    }

    /// Stored keys of this tracker's history that its current versions no longer produce are matched
    /// against those versions (DECISIONS.md::ListeningHistory.swift::key-migration): a key that means
    /// exactly one current version moves there, summing tallies; any other stays as stored.
    static func migrating(_ snapshot: Snapshot, with resolver: SongResolver, artistSlug slug: String) -> Snapshot {
        func resolved(era: String, version: SongVersion) -> String? {
            resolver.versionKey(
                era: era, name: version.name, tag: version.versionTag,
                discriminators: SongResolver.discriminators(of: version)
            )
        }
        var plays = snapshot.plays
        var moved: [String: String] = [:]
        for key in (snapshot.plays[slug] ?? [:]).keys where !resolver.versionKeys.contains(key) {
            let parts = key.components(separatedBy: "::")
            guard parts.count >= 3 else { continue }
            let disc = parts.dropFirst(3).joined(separator: "::")
            if let new = resolver.versionKey(
                era: parts[0], name: parts[1], tag: parts[2],
                discriminators: disc.isEmpty ? [] : [SongResolver.normalized(disc)]
            ), new != key {
                moved[key] = new
            }
        }
        for (old, new) in moved {
            guard let tally = plays[slug]?.removeValue(forKey: old) else { continue }
            let merged = plays[slug]?[new].map { Tally(count: $0.count + tally.count, last: max($0.last, tally.last)) }
            plays[slug, default: [:]][new] = merged ?? tally
        }
        var claims: [String: Int] = [:]
        for entry in snapshot.recent { claims[entry.id, default: 0] += 1 }
        var seen = Set<String>()
        var recent: [RecentPlay] = []
        for entry in snapshot.recent {
            let prefix = "\(entry.artistSlug)::"
            guard entry.artistSlug == slug, entry.id.hasPrefix(prefix) else {
                if seen.insert(entry.id).inserted { recent.append(entry) }
                continue
            }
            let old = String(entry.id.dropFirst(prefix.count))
            var new = moved[old]
            if new == nil, !resolver.versionKeys.contains(old), let key = resolved(era: entry.eraName, version: entry.version),
               key != old {
                new = key
                // A shared key (link-less placeholders) names no version: only a lone claimant takes
                // its tally (moved, so it is not counted twice), never a guess split between siblings.
                if claims[entry.id] == 1, plays[slug]?[key] == nil, let tally = plays[slug]?.removeValue(forKey: old) {
                    plays[slug, default: [:]][key] = tally
                }
            }
            let id = prefix + (new ?? old)
            guard seen.insert(id).inserted else { continue }
            recent.append(id == entry.id ? entry : RecentPlay(
                id: id, artistSlug: entry.artistSlug, artistName: entry.artistName,
                eraName: entry.eraName, eraArt: entry.eraArt, version: entry.version
            ))
        }
        return Snapshot(plays: plays, recent: recent)
    }

    /// Called when a tracker loads: migrates its stored keys against the current data.
    func noteSongs(_ resolver: SongResolver, of artist: Artist) {
        guard plays[artist.slug] != nil || recent.contains(where: { $0.artistSlug == artist.slug }) else { return }
        let before = Snapshot(plays: plays, recent: recent)
        let after = Self.migrating(before, with: resolver, artistSlug: artist.slug)
        guard after.plays != before.plays || after.recent.map(\.id) != before.recent.map(\.id) else { return }
        plays = after.plays
        recent = after.recent
        save()
    }

    // MARK: - Queries

    /// Set lookup: runs once per visible row on every scroll frame.
    func isHeard(_ version: SongVersion, artistSlug: String, eraName: String) -> Bool {
        plays[artistSlug]?[Self.versionKey(eraName: eraName, version: version)] != nil
    }

    func entries(for artistSlug: String) -> [String: Tally] {
        plays[artistSlug] ?? [:]
    }

    // MARK: - Mutations

    /// Counts one play of *version*. Does nothing while history is switched off.
    func record(
        _ version: SongVersion, artistSlug: String, artistName: String,
        eraName: String, eraArt: String?, at date: Date = .now
    ) {
        guard isEnabled else { return }
        let key = Self.versionKey(eraName: eraName, version: version)

        var tally = plays[artistSlug]?[key] ?? Tally(count: 0, last: date)
        tally.count += 1
        tally.last = date
        plays[artistSlug, default: [:]][key] = tally

        let id = "\(artistSlug)::\(key)"
        recent.removeAll { $0.id == id }
        recent.insert(
            RecentPlay(
                id: id, artistSlug: artistSlug, artistName: artistName,
                eraName: eraName, eraArt: eraArt, version: version
            ),
            at: 0
        )
        if recent.count > Self.recentLimit {
            recent.removeLast(recent.count - Self.recentLimit)
        }
        save()
    }

    func clear() {
        plays = [:]
        recent = []
        save()
    }

    // MARK: - Persistence

    private static let storageFile: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("leaksheet", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("listening-history.json")
    }()

    private func load() {
        guard let data = try? Data(contentsOf: fileURL) else { return }
        do {
            let snapshot = try JSONDecoder().decode(Snapshot.self, from: data)
            let migrated = Self.migrating(snapshot)
            plays = migrated.plays
            recent = Array(migrated.recent.prefix(Self.recentLimit))
            if migrated.plays != snapshot.plays || migrated.recent.map(\.id) != snapshot.recent.map(\.id) { save() }
        } catch {
            Self.log.error("""
                Failed to decode listening history (\(data.count, privacy: .public) bytes): \
                \(error.localizedDescription, privacy: .public)
                """)
            // Keep the unreadable file, as favourites do: the next save would replace it.
            let aside = fileURL.deletingPathExtension().appendingPathExtension("unreadable.json")
            try? FileManager.default.removeItem(at: aside)
            try? FileManager.default.moveItem(at: fileURL, to: aside)
        }
    }

    /// Persist off the main actor and coalesce bursts of plays into one write.
    private func save() {
        let snapshot = Snapshot(plays: plays, recent: recent)
        let file = fileURL
        let logger = Self.log
        saveTask?.cancel()
        saveTask = Task {
            try? await Task.sleep(for: .milliseconds(150))
            if Task.isCancelled { return }
            await Self.persist(snapshot, to: file, logger: logger)
        }
    }

    /// Persist immediately (the app is backgrounding). Awaits the in-flight write
    /// rather than cancelling it, so an older snapshot cannot land last.
    func flush() async {
        let inFlight = saveTask
        saveTask = nil
        inFlight?.cancel()
        await inFlight?.value
        await Self.persist(Snapshot(plays: plays, recent: recent), to: fileURL, logger: Self.log)
    }

    // @concurrent keeps the JSON encode and write off the main actor, as in FavouritesManager.
    @concurrent
    private nonisolated static func persist(
        _ snapshot: Snapshot, to file: URL, logger: Logger
    ) async {
        do {
            let data = try JSONEncoder().encode(snapshot)
            try data.write(to: file, options: .atomic)
        } catch {
            logger.error("Failed to save listening history: \(error.localizedDescription, privacy: .public)")
        }
    }
}

// MARK: - Summaries

extension ListeningHistory {
    /// One era's listening, summed over its versions.
    struct EraListening: Equatable {
        /// Distinct versions played at least once.
        let heard: Int
        /// Versions in the era: the denominator for `heard`.
        let versions: Int
        let plays: Int
        let last: Date?
    }

    /// Takes one artist's tallies (`entries(for:)`), so each version is a single key lookup.
    static func eraListening(_ era: Era, entries: [String: Tally]) -> EraListening {
        let versions = era.allSongs.flatMap(\.versions)
        var heard = 0
        var plays = 0
        var last: Date?
        for version in versions {
            guard let tally = entries[versionKey(eraName: era.name, version: version)] else { continue }
            heard += 1
            plays += tally.count
            last = max(last ?? tally.last, tally.last)
        }
        return EraListening(heard: heard, versions: versions.count, plays: plays, last: last)
    }

    /// Eras with plays, most played first; ties sort by name. Eras never played are dropped.
    static func topEras(in artist: Artist, entries: [String: Tally], limit: Int = 5) -> [(name: String, plays: Int)] {
        artist.eras
            .map { (name: $0.name, plays: eraListening($0, entries: entries).plays) }
            .filter { $0.plays > 0 }
            .sorted { $0.plays != $1.plays ? $0.plays > $1.plays : $0.name < $1.name }
            .prefix(limit)
            .map { $0 }
    }
}

/// Whether a play counts as heard: 30 seconds listened, or half the track when its length is known.
/// Half only binds below 60 seconds, since 30 seconds comes first above that.
nonisolated enum PlayThreshold {
    static func reached(listened: TimeInterval, duration: TimeInterval) -> Bool {
        if listened >= 30 { return true }
        guard duration > 0 else { return false }
        return listened >= duration * 0.5
    }
}
