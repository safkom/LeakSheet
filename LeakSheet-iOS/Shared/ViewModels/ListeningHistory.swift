import Foundation
import Observation
import OSLog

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
        let id: String
        let artistSlug: String
        let artistName: String
        let eraName: String
        let eraArt: String?
        let version: SongVersion
    }

    nonisolated struct Snapshot: Codable, Sendable {
        var plays: [String: [String: Tally]]
        var recent: [RecentPlay]

        init(plays: [String: [String: Tally]], recent: [RecentPlay]) {
            self.plays = plays
            self.recent = recent
        }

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

    private(set) var plays: [String: [String: Tally]] = [:]
    private(set) var recent: [RecentPlay] = []

    @ObservationIgnored private let fileURL: URL
    @ObservationIgnored private let defaults: UserDefaults
    @ObservationIgnored private var saveTask: Task<Void, Never>?
    @ObservationIgnored private var unread = false

    var isEnabled: Bool {
        defaults.object(forKey: Self.enabledKey) as? Bool ?? true
    }

    init(fileURL: URL, defaults: UserDefaults) {
        self.fileURL = fileURL
        self.defaults = defaults
        load()
    }

    // MARK: - Key

    static func versionKey(eraName: String, version: SongVersion) -> String {
        let name = version.derivedBaseName
        let base = "\(eraName)::\(Song.nameKey(name))::\(version.versionTag ?? "")".lowercased()
        guard Song.isPlaceholderName(name),
              let discriminator = FavouritesManager.discriminator(for: version),
              !discriminator.isEmpty
        else { return base }
        return "\(base)::\(discriminator)"
    }

    private static func legacyVersionKey(eraName: String, version: SongVersion) -> String {
        var name = version.name.trimmingCharacters(in: .whitespaces)
        if let tag = version.versionTag, name.lowercased().hasSuffix(" [\(tag)]".lowercased()) {
            name = String(name.dropLast(tag.count + 3)).trimmingCharacters(in: .whitespaces)
        }
        let base = "\(eraName)::\(Song.nameKey(name))::\(version.versionTag ?? "")".lowercased()
        guard Song.isPlaceholderName(name), let link = version.links?.first, !link.isEmpty else { return base }
        return "\(base)::\(link)"
    }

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
        var claims: [String: Int] = [:]
        for entry in recent { claims[entry.id, default: 0] += 1 }
        for index in recent.indices {
            let entry = recent[index]
            let oldId = "\(entry.artistSlug)::"
            var key = entry.id.hasPrefix(oldId) ? String(entry.id.dropFirst(oldId.count)) : nil
            if let current = key { key = upgradedKey(current) }
            let new = versionKey(eraName: entry.eraName, version: entry.version)
            let legacy = legacyVersionKey(eraName: entry.eraName, version: entry.version)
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

    func isHeard(_ version: SongVersion, artistSlug: String, eraName: String) -> Bool {
        plays[artistSlug]?[Self.versionKey(eraName: eraName, version: version)] != nil
    }

    func entries(for artistSlug: String) -> [String: Tally] {
        plays[artistSlug] ?? [:]
    }

    // MARK: - Mutations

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
        let data: Data
        switch StoredFile.read(fileURL, name: "listening history") {
        case .missing: return
        case .unreadable:
            unread = true
            return
        case .data(let stored): data = stored
        }
        do {
            let snapshot = try JSONDecoder().decode(Snapshot.self, from: data)
            let migrated = Self.migrating(snapshot)
            plays = migrated.plays
            recent = Array(migrated.recent.prefix(Self.recentLimit))
            if migrated.plays != snapshot.plays || migrated.recent.map(\.id) != snapshot.recent.map(\.id) { save() }
        } catch {
            Telemetry.report(
                "Failed to decode listening history (\(data.count) bytes): \(error)", category: "Storage"
            )
            StoredFile.setAside(fileURL)
        }
    }

    func reloadIfUnread() {
        guard unread else { return }
        unread = false
        load()
        guard unread else { return }
        unread = false
        StoredFile.setAside(fileURL)
    }

    private func save() {
        guard !unread else { return }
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

    func flush() async {
        let inFlight = saveTask
        saveTask = nil
        inFlight?.cancel()
        await inFlight?.value
        guard !unread else { return }
        await Self.persist(Snapshot(plays: plays, recent: recent), to: fileURL, logger: Self.log)
    }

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
    struct EraListening: Equatable {
        let heard: Int
        let versions: Int
        let plays: Int
        let last: Date?
    }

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

    static func topEras(in artist: Artist, entries: [String: Tally], limit: Int = 5) -> [(name: String, plays: Int)] {
        artist.eras
            .map { (name: $0.name, plays: eraListening($0, entries: entries).plays) }
            .filter { $0.plays > 0 }
            .sorted { $0.plays != $1.plays ? $0.plays > $1.plays : $0.name < $1.name }
            .prefix(limit)
            .map { $0 }
    }
}

nonisolated enum PlayThreshold {
    static func reached(listened: TimeInterval, duration: TimeInterval) -> Bool {
        if listened >= 30 { return true }
        guard duration > 0 else { return false }
        return listened >= duration * 0.5
    }
}
