import Foundation

// MARK: - Artist

nonisolated struct Artist: Codable, Identifiable, Hashable, Sendable {
    let name: String
    let slug: String
    let sourceUrl: String?
    let eras: [Era]
    let trackerStats: TrackerStats?
    let notices: [Notice]?
    let totalSongs: Int?
    let totalVersions: Int?
    let tabs: [TabSection]?

    var id: String { slug }

    var computedTotalSongs: Int {
        totalSongs ?? eras.reduce(0) { $0 + $1.computedSongCount }
    }

    var computedTotalVersions: Int {
        totalVersions ?? eras.reduce(0) { $0 + $1.computedVersionCount }
    }

    enum CodingKeys: String, CodingKey {
        case name, slug, eras, notices, tabs
        case sourceUrl = "source_url"
        case trackerStats = "tracker_stats"
        case totalSongs = "total_songs"
        case totalVersions = "total_versions"
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(slug)
    }

    static func == (lhs: Artist, rhs: Artist) -> Bool {
        lhs.slug == rhs.slug
    }
}

// MARK: - Era

nonisolated struct Era: Codable, Identifiable, Hashable, Sendable {
    let name: String
    let altNames: [String]?
    let description: String?
    let timeline: [TimelineEvent]?
    let artUrl: String?
    let sections: [Section]?
    let songCount: Int?
    let versionCount: Int?
    var stats: EraStats? = nil
    var titleArtUrl: String? = nil

    var id: String { name }

    var allSongs: [Song] {
        sections?.flatMap(\.songs) ?? []
    }

    var computedSongCount: Int {
        songCount ?? allSongs.count
    }

    var computedVersionCount: Int {
        versionCount ?? allSongs.reduce(0) { $0 + $1.versions.count }
    }

    enum CodingKeys: String, CodingKey {
        case name, description, timeline, sections
        case altNames = "alt_names"
        case artUrl = "art_url"
        case titleArtUrl = "title_art_url"
        case songCount = "song_count"
        case versionCount = "version_count"
        case stats
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(name)
    }

    static func == (lhs: Era, rhs: Era) -> Bool {
        lhs.name == rhs.name
    }
}

nonisolated struct EraStats: Codable, Hashable, Sendable {
    let ogFiles: Int?
    let full: Int?
    let totalFull: Int?
    let tagged: Int?
    let partial: Int?
    let snippets: Int?
    let stemBounces: Int?
    let unavailable: Int?
    let statedTotal: Int?
    let total: Int?
    let releaseTypes: [String: Int]?

    enum CodingKeys: String, CodingKey {
        case full, tagged, partial, snippets, unavailable, total
        case ogFiles = "og_files"
        case totalFull = "total_full"
        case stemBounces = "stem_bounces"
        case statedTotal = "stated_total"
        case releaseTypes = "release_types"
    }
}

// MARK: - Section

nonisolated struct Section: Codable, Identifiable, Hashable, Sendable {
    let name: String
    let group: String?
    let songs: [Song]
    var notes: String? = nil

    var id: String { name + (group ?? "") }

    func hash(into hasher: inout Hasher) {
        hasher.combine(name)
        hasher.combine(group)
    }

    static func == (lhs: Section, rhs: Section) -> Bool {
        lhs.name == rhs.name && lhs.group == rhs.group
    }
}

// MARK: - Song

nonisolated struct Song: Codable, Identifiable, Hashable, Sendable {
    let baseName: String
    let songKey: String?
    let versions: [SongVersion]
    let badge: String?
    var unfilteredVersions: [SongVersion]? = nil
    var evolution: Int? = nil
    var evolutionOrder: [Int]? = nil

    var allVersions: [SongVersion] { unfilteredVersions ?? versions }

    var id: String { baseName }

    var primary: SongVersion? { versions.first }

    static let placeholderBaseNames: Set<String> = [
        "???", "??", "?", "unknown", "untitled", "tba", "n/a", "multiple unknown"
    ]

    var isPlaceholder: Bool {
        Self.isPlaceholderName(baseName)
    }

    nonisolated static func isPlaceholderName(_ name: String) -> Bool {
        let named = String(name.unicodeScalars.drop(while: isLeadingSymbol)).trimmingCharacters(in: .whitespacesAndNewlines)
        if named.hasSuffix(" -") { return true }
        var core = named.components(separatedBy: " - ").last ?? named
        core = core.trimmingCharacters(in: .whitespacesAndNewlines)
        while core.hasSuffix("*") { core.removeLast() }
        core = core.trimmingCharacters(in: .whitespacesAndNewlines)
        if core.hasPrefix("["), core.hasSuffix("]"), core.count >= 2 {
            core = String(core.dropFirst().dropLast()).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if placeholderBaseNames.contains(core.lowercased()) { return true }
        if !core.isEmpty, core.allSatisfy({ $0 == "?" }) { return true }
        return core.lowercased().hasPrefix("unknown") && core.wholeMatch(of: /(?i)unknown\s+\[[^\]]+\]/) != nil
    }

    nonisolated static func strippingLeadingSymbols(_ name: String) -> String {
        String(name.unicodeScalars.drop(while: isLeadingSymbol)).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    nonisolated static func isLeadingSymbol(_ scalar: Unicode.Scalar) -> Bool {
        if scalar == "\n" { return false }
        if scalar.properties.isWhitespace || scalar == "\u{FE0F}" || scalar == "\u{200D}" { return true }
        guard scalar.value >= 0x2000 else { return false }
        if scalar == "\u{203C}" || scalar == "\u{2049}" { return true }
        switch scalar.properties.generalCategory {
        case .otherSymbol, .modifierSymbol: return true
        default: return false
        }
    }

    var computedBadge: Badge? {
        if let rawBadge = badge { return Badge(rawValue: rawBadge) }
        return Badge.mostSignificant(in: versions)
    }

    var hasMultipleVersions: Bool {
        versions.count > 1
    }

    private static let qualityRank: [String: Int] = [
        "Lossless": 6, "CD Quality": 5, "High Quality": 4,
        "Recording": 3, "Low Quality": 2, "Not Available": 0
    ]
    private static let availabilityRank: [String: Int] = [
        "OG File": 8, "Full": 7, "Tagged": 6, "Partial": 5,
        "Snippet": 4, "Stem Bounce": 3, "Beat Only": 2, "Confirmed": 1
    ]

    var bestVersion: SongVersion? {
        Self.best(of: versions)
    }

    var bestPlayableVersion: SongVersion? {
        Self.best(of: versions.filter(\.isStreamable)) ?? bestVersion
    }

    var keyVersion: SongVersion? {
        Self.best(of: allVersions.filter(\.isStreamable)) ?? Self.best(of: allVersions)
    }

    private static func best(of candidates: [SongVersion]) -> SongVersion? {
        candidates.max { lhs, rhs in
            let lhsQuality = Self.qualityRank[lhs.quality ?? ""] ?? 1
            let rhsQuality = Self.qualityRank[rhs.quality ?? ""] ?? 1
            if lhsQuality != rhsQuality { return lhsQuality < rhsQuality }
            let lhsAvailability = Self.availabilityRank[lhs.availableLength ?? ""] ?? 0
            let rhsAvailability = Self.availabilityRank[rhs.availableLength ?? ""] ?? 0
            return lhsAvailability < rhsAvailability
        }
    }

    enum CodingKeys: String, CodingKey {
        case versions, badge, evolution
        case evolutionOrder = "evolution_order"
        case baseName = "base_name"
        case songKey = "song_key"
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(baseName)
    }

    static func == (lhs: Song, rhs: Song) -> Bool {
        lhs.baseName == rhs.baseName && lhs.versions == rhs.versions
    }
}

// MARK: - Song version-filter helper

extension Song {
    nonisolated func withFilteredVersions(_ filter: (SongVersion) -> Bool) -> Song? {
        let kept = versions.filter(filter)
        guard !kept.isEmpty else { return nil }
        let keptBadge = Badge.mostSignificant(in: kept)?.rawValue ?? badge
        return Song(
            baseName: baseName, songKey: songKey, versions: kept, badge: keptBadge,
            unfilteredVersions: unfilteredVersions ?? versions,
            evolution: evolution, evolutionOrder: evolutionOrder
        )
    }
}

// MARK: - Song names

extension Song {
    nonisolated static func nameKey(_ name: String) -> String {
        let key = foldedName(name)
        return key.isEmpty ? name.lowercased().trimmingCharacters(in: .whitespaces) : key
    }

    nonisolated static func foldedName(_ name: String) -> String {
        let visible = String(String.UnicodeScalarView(name.unicodeScalars.filter { $0.properties.generalCategory != .format }))
        let folded = visible.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
        var key = ""
        var pendingSpace = false
        for character in folded {
            if "'\u{2018}\u{2019}".contains(character) { continue }
            if character.isWhitespace || ",.:;!?\"\u{201C}\u{201D}".contains(character) {
                pendingSpace = !key.isEmpty
                continue
            }
            if pendingSpace { key.append(" ") }
            pendingSpace = false
            key.append(character)
        }
        return key
    }

    nonisolated static func nameKeys(ofTitle title: String) -> Set<String> {
        var keys: Set<String> = [nameKey(title)]
        let parts = title.components(separatedBy: " / ")
        if parts.count > 1 {
            keys.formUnion(parts.map(nameKey))
        }
        keys.remove("")
        return keys
    }

    nonisolated var titleKeys: Set<String> {
        isPlaceholder ? [] : Self.nameKeys(ofTitle: baseName)
    }

    nonisolated var altTitleKeys: Set<String> {
        var keys: Set<String> = []
        for version in allVersions {
            for alt in version.altTitles ?? [] {
                keys.formUnion(Self.nameKeys(ofTitle: alt))
            }
        }
        return keys
    }
}

// MARK: - SongVersion

// MARK: - MiscEntry

// MARK: - TabSection

// MARK: - Badge

// MARK: - TrackerStats

// MARK: - Notice

// MARK: - TimelineEvent

// MARK: - DiscoveryArtist
