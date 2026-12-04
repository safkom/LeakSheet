import Foundation

/// One loaded tracker, indexed to answer which current song or version a stored thing means:
/// a version in hand (player, details sheet) and a favourite or history key written under an
/// older key shape. DECISIONS.md::SongResolver.swift::owner-index
final class SongResolver {
    nonisolated struct Owner: Equatable, Sendable {
        let baseName: String
        /// The favourite-key discriminators of the owning song: every version's for a placeholder.
        let discriminators: [String?]
    }

    struct Hit {
        let eraName: String
        let song: Song
        let version: SongVersion
    }

    /// `SongVersion.ownerKey` → the song owning that version. A key two different songs claim
    /// (link-less namesakes) is absent: DECISIONS.md::SongResolver.swift::owner-index.
    let owners: [String: Owner]
    private let songs: [(eraName: String, song: Song)]
    private var built: Index?

    /// The parts only a migration needs, built on first use: they cost a regex pass per version.
    private struct Index {
        var versionKeys: Set<String> = []
        var bySongIdentity: [String: [Song]] = [:]
        var byVersionIdentity: [String: [Hit]] = [:]
        var byDiscriminator: [String: [Hit]] = [:]
    }

    var isIndexBuilt: Bool { built != nil }

    private var index: Index {
        if let built { return built }
        var index = Index()
        for (eraName, song) in songs {
            let eraKey = eraName.lowercased()
            index.bySongIdentity["\(eraKey)|\(Self.songIdentity(song.baseName))", default: []].append(song)
            for version in song.allVersions {
                index.versionKeys.insert(ListeningHistory.versionKey(eraName: eraName, version: version))
                let hit = Hit(eraName: eraName, song: song, version: version)
                index.byVersionIdentity[
                    "\(eraKey)|\(Self.versionIdentity(name: version.name, tag: version.versionTag))", default: []
                ].append(hit)
                for disc in Self.discriminators(of: version) {
                    index.byDiscriminator["\(eraKey)|\(disc)", default: []].append(hit)
                }
            }
        }
        built = index
        return index
    }

    /// Every `ListeningHistory.versionKey` the tracker produces now.
    var versionKeys: Set<String> { index.versionKeys }

    init(artist: Artist) {
        var songs: [(eraName: String, song: Song)] = []
        var claims = Claims<Owner>()
        for era in artist.eras {
            for song in era.allSongs {
                songs.append((era.name, song))
                let owner = Owner(
                    baseName: song.baseName,
                    discriminators: song.isPlaceholder ? FavouritesManager.favouriteDiscriminators(for: song) : [nil]
                )
                for version in song.allVersions { claims.claim(version.ownerKey(era: era.name), owner) }
            }
        }
        self.songs = songs
        self.owners = claims.resolved
    }

    /// The owning song's name for a version, nil when the tracker has no single owner for it.
    func baseName(of version: SongVersion, era: String) -> String? {
        owners[version.ownerKey(era: era)]?.baseName
    }

    // MARK: - Current keys

    /// Every favourite key a song of this tracker may be stored under now.
    func favouriteKeys(identity: String) -> Set<String> {
        var keys = Set<String>()
        for (eraName, song) in songs {
            keys.formUnion(FavouritesManager.favouriteKeys(for: song, identity: identity, eraName: eraName))
        }
        return keys
    }

    // MARK: - Stored shapes

    /// The one song a stored favourite means, or nil when none or several could be it.
    func song(era: String, name: String, discriminators discs: [String]) -> Song? {
        let eraKey = era.lowercased()
        if Song.isPlaceholderName(name) {
            let songs = discs.flatMap { index.byDiscriminator["\(eraKey)|\($0)"] ?? [] }.map(\.song)
            return Self.unique(songs)
        }
        for variant in Self.variants(of: name) {
            if let found = index.bySongIdentity["\(eraKey)|\(Self.songIdentity(variant))"], let song = Self.unique(found) {
                return song
            }
        }
        return nil
    }

    /// The one history key a stored version key means, or nil when none or several could be it.
    func versionKey(era: String, name: String, tag: String?, discriminators discs: [String]) -> String? {
        let eraKey = era.lowercased()
        var hits: [Hit] = []
        if Song.isPlaceholderName(name) {
            hits = discs.flatMap { index.byDiscriminator["\(eraKey)|\($0)"] ?? [] }
        } else {
            for variant in Self.variants(of: name) {
                hits = index.byVersionIdentity["\(eraKey)|\(Self.versionIdentity(name: variant, tag: tag))"] ?? []
                if !hits.isEmpty { break }
            }
        }
        let keys = Set(hits.map { ListeningHistory.versionKey(eraName: $0.eraName, version: $0.version) })
        return keys.count == 1 ? keys.first : nil
    }

    private static func unique(_ songs: [Song]) -> Song? {
        // Placeholder songs share a name: their first version tells them apart.
        let ids = Set(songs.map { "\($0.baseName)|\($0.allVersions.first?.ownerKey(era: "") ?? "")" })
        return ids.count == 1 ? songs.first : nil
    }

    // MARK: - Normal forms

    /// The name, then the name without an `Artist - ` prefix: the backend now joins that into the title.
    private static func variants(of name: String) -> [String] {
        let bare = Song.strippingLeadingSymbols(name)
        guard let range = bare.range(of: " - ") else { return [bare] }
        return [bare, String(bare[range.upperBound...])]
    }

    /// Title without symbols or non-descriptive tags, plus the descriptive tags: a stored
    /// "X [Clean]" and a fresh "X" are one song, "X" and "X [Music Video]" never are.
    private static func songIdentity(_ name: String) -> String {
        let (base, tags) = SongVersion.splitTags(Song.strippingLeadingSymbols(name))
        let descriptive = tags.map { $0.lowercased() }.filter(isDescriptive).sorted()
        return Song.nameKey(base) + "|" + descriptive.joined(separator: ",")
    }

    /// Title plus every tag, wherever it was written (name or tag column).
    private static func versionIdentity(name: String, tag: String?) -> String {
        let (base, nameTags) = SongVersion.splitTags(Song.strippingLeadingSymbols(name))
        let tags = (tag ?? "").components(separatedBy: ",").map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
            + nameTags.map { $0.lowercased() }
        return Song.nameKey(base) + "|" + Set(tags.filter { !$0.isEmpty }).sorted().joined(separator: ",")
    }

    private static func isDescriptive(_ tag: String) -> Bool {
        SongVersion.descriptiveTags.contains { $0.lowercased() == tag }
    }

    /// Every way a version may have been told apart from its namesakes, in the form both the stored
    /// and the fresh side reach: a `google.com/url` wrapper and an OG `#1:` lead-in are gone.
    static func discriminators(of version: SongVersion) -> [String] {
        var found = (version.links ?? []).map(normalized)
        found += version.allOgFilenames.map { normalized("og:" + $0) }
        if let notes = version.notes?.trimmingCharacters(in: .whitespacesAndNewlines), !notes.isEmpty {
            found.append(normalized("notes:" + notes))
        }
        return found.filter { !$0.isEmpty }
    }

    /// A stored discriminator in the same form.
    static func normalized(_ discriminator: String) -> String {
        var text = discriminator.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.hasPrefix("og:") {
            text = "og:" + text.dropFirst(3).replacing(/^\s*#\d+\s*:\s*/, with: "")
        } else if !text.hasPrefix("notes:"), let url = URLComponents(string: text),
                  url.host?.lowercased().hasSuffix("google.com") == true, url.path == "/url",
                  let target = url.queryItems?.first(where: { $0.name == "q" || $0.name == "url" })?.value,
                  !target.isEmpty {
            text = target
        }
        return text.lowercased()
    }
}

/// Key → value claims where a key two different values claim is dropped, never won by the last.
nonisolated struct Claims<Value: Equatable & Sendable>: Sendable {
    private var table: [String: Value] = [:]
    private var ambiguous: Set<String> = []

    mutating func claim(_ key: String, _ value: Value) {
        if let existing = table[key], existing != value { ambiguous.insert(key) }
        table[key] = value
    }

    var resolved: [String: Value] { table.filter { !ambiguous.contains($0.key) } }
}
