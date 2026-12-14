import Foundation

final class SongResolver {
    nonisolated struct Owner: Equatable, Sendable {
        let baseName: String
        let discriminators: [String?]
    }

    struct Hit {
        let eraName: String
        let song: Song
        let version: SongVersion
    }

    let owners: [String: Owner]
    private let songs: [(eraName: String, song: Song)]
    private var built: Index?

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

    func baseName(of version: SongVersion, era: String) -> String? {
        owners[version.ownerKey(era: era)]?.baseName
    }

    // MARK: - Current keys

    func favouriteKeys(identity: String) -> Set<String> {
        var keys = Set<String>()
        for (eraName, song) in songs {
            keys.formUnion(FavouritesManager.favouriteKeys(for: song, identity: identity, eraName: eraName))
        }
        return keys
    }

    // MARK: - Stored shapes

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
        let ids = Set(songs.map { "\($0.baseName)|\($0.allVersions.first?.ownerKey(era: "") ?? "")" })
        return ids.count == 1 ? songs.first : nil
    }

    // MARK: - Normal forms

    private static func variants(of name: String) -> [String] {
        let bare = Song.strippingLeadingSymbols(name)
        guard let range = bare.range(of: " - ") else { return [bare] }
        return [bare, String(bare[range.upperBound...])]
    }

    private static func songIdentity(_ name: String) -> String {
        let (base, tags) = SongVersion.splitTags(Song.strippingLeadingSymbols(name))
        let descriptive = tags.map { $0.lowercased() }.filter(isDescriptive).sorted()
        return Song.nameKey(base) + "|" + descriptive.joined(separator: ",")
    }

    private static func versionIdentity(name: String, tag: String?) -> String {
        let (base, nameTags) = SongVersion.splitTags(Song.strippingLeadingSymbols(name))
        let tags = (tag ?? "").components(separatedBy: ",").map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
            + nameTags.map { $0.lowercased() }
        return Song.nameKey(base) + "|" + Set(tags.filter { !$0.isEmpty }).sorted().joined(separator: ",")
    }

    private static func isDescriptive(_ tag: String) -> Bool {
        SongVersion.descriptiveTags.contains { $0.lowercased() == tag }
    }

    static func discriminators(of version: SongVersion) -> [String] {
        var found = (version.links ?? []).map(normalized)
        found += version.allOgFilenames.map { normalized("og:" + $0) }
        if let notes = version.notes?.trimmingCharacters(in: .whitespacesAndNewlines), !notes.isEmpty {
            found.append(normalized("notes:" + notes))
        }
        return found.filter { !$0.isEmpty }
    }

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

nonisolated struct Claims<Value: Equatable & Sendable>: Sendable {
    private var table: [String: Value] = [:]
    private var ambiguous: Set<String> = []

    mutating func claim(_ key: String, _ value: Value) {
        if let existing = table[key], existing != value { ambiguous.insert(key) }
        table[key] = value
    }

    var resolved: [String: Value] { table.filter { !ambiguous.contains($0.key) } }
}
