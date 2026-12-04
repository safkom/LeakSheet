import Foundation
import Testing

@testable import LeakSheet

private let pillows = "https://pillows.su/f/"

private func artist(_ songs: String) throws -> Artist {
    let json = """
    {"name": "T", "slug": "t", "eras": [{"name": "Era", "sections": [{"name": "S", "songs": [\(songs)]}]}]}
    """
    return try JSONDecoder().decode(Artist.self, from: Data(json.utf8))
}

private func song(_ base: String, _ versions: String...) -> String {
    #"{"base_name": "\#(base)", "versions": [\#(versions.joined(separator: ","))]}"#
}

private func ver(_ name: String, tag: String? = nil, link: String? = nil, og: String? = nil) -> String {
    var fields = [#""name": "\#(name)""#]
    if let tag { fields.append(#""version_tag": "\#(tag)""#) }
    if let link { fields.append(#""links": ["\#(link)"]"#) }
    if let og { fields.append(#""og_filenames": ["\#(og)"]"#) }
    return "{" + fields.joined(separator: ",") + "}"
}

// MARK: - I1: a version finds its owning song

private nonisolated let shapeIndices = [0, 1, 2, 3, 4]

@MainActor
struct VersionOwnerTests {
    // Each row: the fresh wire's song, with a version whose own name no longer equals it.
    private static let shapes: [(song: String, version: String)] = [
        ("Moon Tape", ver("Nova Vale - Moon Tape", link: pillows + "a1")),  // joined prefix
        ("Glass House", ver("???", link: pillows + "a2")),  // renamed placeholder
        ("Neon Sign", ver("💿 Neon Sign", link: pillows + "a3")),  // symbol stripped
        ("Dune", ver("Dune [OG]", tag: "OG", link: pillows + "a4")),  // tag moved
        ("Dune Two", ver("Dune Two [Clean] [V2]", tag: "V2, Clean", link: pillows + "a5"))  // second tag
    ]

    private func tracker() throws -> Artist {
        try artist(Self.shapes.map { song($0.song, $0.version) }.joined(separator: ","))
    }

    @Test(arguments: shapeIndices)
    func `every join shape resolves to its song through the index`(index: Int) throws {
        let artist = try tracker()
        let resolver = SongResolver(artist: artist)
        let owning = artist.eras[0].allSongs[index]
        let version = owning.versions[0]
        let owner = try #require(resolver.owners[version.ownerKey(era: "Era")])
        #expect(owner.baseName == owning.baseName)
        // Favourite paths: the same keys the song row uses.
        let viaVersion = FavouritesManager.favouriteKeys(
            forVersion: version, siblings: owner.discriminators, baseName: owner.baseName, identity: "t", eraName: "Era"
        )
        #expect(viaVersion == FavouritesManager.favouriteKeys(for: owning, identity: "t", eraName: "Era"))
    }

    @Test(arguments: shapeIndices)
    func `cross-era refs find the song of a bare version`(index: Int) throws {
        let artist = try tracker()
        let owning = artist.eras[0].allSongs[index]
        let payload = SongDetailPayload(
            song: nil, version: owning.versions[0], artistName: "T", artistSlug: "t", eraName: "Era", eraArt: nil
        )
        let refs = ArtistViewModel(artist: artist).crossEraRefs(for: payload)
        #expect(refs.map(\.song.baseName) == [owning.baseName])
    }

    @Test func `without the tracker a version falls back to its derived name`() {
        let v = SongVersion(name: "Moon Tape", versionTag: "V2", links: [pillows + "z"])
        #expect(FavouritesManager.favouriteKeys(forVersion: v, siblings: nil, identity: "t", eraName: "Era")
            == ["t::era::moon tape"])
    }
}

// MARK: - I2: history keys from shipped shapes

@MainActor
struct HistoryShapeMigrationTests {
    private let when = Date(timeIntervalSince1970: 1_000_000)
    private let wrapped = "https://www.google.com/url?q=" + pillows + "g1&sa=D"

    // Fresh wire.
    private func tracker() throws -> (Artist, [String: SongVersion]) {
        let versions = [
            "og": SongVersion(name: "Moon Tape", versionTag: "OG", links: [pillows + "h1"]),
            "mv": SongVersion(name: "Lunar Tape", versionTag: "V2, Music Video", links: [pillows + "h2"]),
            "clean": SongVersion(name: "Dune", versionTag: "V77, Clean", links: [pillows + "h3"]),
            "symbol": SongVersion(name: "Neon Sign", links: [pillows + "h4"]),
            "prefix": SongVersion(name: "Glass Tape", links: [pillows + "h5"]),
            "plain": SongVersion(name: "Lunar Tape", links: [pillows + "h6"]),
            "ph": SongVersion(name: "???", links: [pillows + "g1"])
        ]
        let json = try artist(
            versions.map { song($0.value.name, ver($0.value.name, tag: $0.value.versionTag, link: $0.value.links?[0])) }
                .joined(separator: ",")
        )
        return (json, versions)
    }

    private func key(_ v: SongVersion) -> String { ListeningHistory.versionKey(eraName: "Era", version: v) }

    @Test func `every shipped key shape moves to the key the fresh wire produces`() throws {
        let (artist, v) = try tracker()
        let table: [(String, String, SongVersion)] = [
            ("era::moon tape [og]::", "og", try #require(v["og"])),
            ("era::lunar tape [music video]::v2", "mv", try #require(v["mv"])),
            ("era::dune [clean]::v77", "clean", try #require(v["clean"])),
            ("era::💿 neon sign::", "symbol", try #require(v["symbol"])),
            ("era::nova vale - glass tape::", "prefix", try #require(v["prefix"])),
            ("era::???::::" + wrapped, "ph", try #require(v["ph"]))
        ]
        for (old, label, fresh) in table {
            let old1 = SongVersion(name: "old", links: [wrapped])
            let snapshot = ListeningHistory.Snapshot(
                plays: ["t": [old: .init(count: 3, last: when)]],
                recent: [.init(id: "t::" + old, artistSlug: "t", artistName: "T", eraName: "Era", eraArt: nil, version: old1)]
            )
            let migrated = ListeningHistory.migrating(snapshot, with: SongResolver(artist: artist), artistSlug: "t")
            #expect(migrated.plays["t"]?[key(fresh)]?.count == 3, "\(label)")
            #expect(migrated.plays["t"]?[old] == nil || old == key(fresh), "\(label)")
            #expect(migrated.recent.map(\.id) == ["t::" + key(fresh)], "\(label)")
            // Idempotent.
            let again = ListeningHistory.migrating(migrated, with: SongResolver(artist: artist), artistSlug: "t")
            #expect(again.plays == migrated.plays, "\(label)")
            #expect(again.recent.map(\.id) == migrated.recent.map(\.id), "\(label)")
        }
    }

    @Test func `two distinct songs are never merged`() throws {
        let (artist, v) = try tracker()
        let video = key(try #require(v["mv"]))
        let plain = key(try #require(v["plain"]))
        #expect(video != plain)
        let snapshot = ListeningHistory.Snapshot(
            plays: ["t": [
                video: .init(count: 2, last: when), plain: .init(count: 5, last: when)
            ]],
            recent: []
        )
        let migrated = ListeningHistory.migrating(snapshot, with: SongResolver(artist: artist), artistSlug: "t")
        #expect(migrated.plays["t"]?[video]?.count == 2)
        #expect(migrated.plays["t"]?[plain]?.count == 5)
    }

    @Test func `recents rebuild their key from the migrated one`() throws {
        let (artist, v) = try tracker()
        let fresh = try #require(v["og"])
        let snapshotVersion = SongVersion(name: "Moon Tape [OG]", links: [pillows + "h1"])
        let snapshot = ListeningHistory.Snapshot(
            plays: [:],
            recent: [.init(
                id: "t::era::moon tape [og]::", artistSlug: "t", artistName: "T", eraName: "Era", eraArt: nil,
                version: snapshotVersion
            )]
        )
        let migrated = ListeningHistory.migrating(snapshot, with: SongResolver(artist: artist), artistSlug: "t")
        #expect(migrated.recent.map(\.id) == ["t::" + key(fresh)])
    }
}

// MARK: - I3 and M2: favourites against the loaded tracker

@MainActor
struct FavouriteShapeMigrationTests {
    private func entry(_ name: String, snapshot: SongVersion? = nil) -> FavouritesManager.FavouriteEntry {
        FavouritesManager.FavouriteEntry(
            key: FavouritesManager.key(
                artistSlug: "t", eraName: "Era", baseName: name, discriminator: FavouritesManager.discriminator(for: snapshot)
            ),
            artistSlug: "t", artistName: "T", sourceUrl: nil, eraName: "Era", eraArt: nil, songBaseName: name,
            songVersionCount: 1, badge: nil, addedAt: Date(timeIntervalSince1970: 1), primaryVersion: snapshot,
            primaryVersionName: nil, primaryVersionTag: nil, links: nil, quality: nil, availableLength: nil,
            notes: nil, trackLength: nil, leakDate: nil
        )
    }

    private func tracker() throws -> Artist {
        try artist([
            song("Dune", ver("Dune", tag: "V77, Clean", link: pillows + "b1")),
            song("Song", ver("Song", tag: "File 2", link: pillows + "b2")),
            song("Moon Tape", ver("Nova Vale - Moon Tape", link: pillows + "b3")),
            song("Neon Sign", ver("Neon Sign", link: pillows + "b4")),
            song("Moon Tape [Music Video]", ver("Moon Tape", tag: "Music Video", link: pillows + "b5")),
            song("Glass House", ver("???", link: pillows + "b6")),
            song("???", ver("???", link: pillows + "b7", og: "keep.mp3")),
            song("???", ver("???", og: "demo.mp3"))
        ].joined(separator: ","))
    }

    private func migrate(_ entries: [FavouritesManager.FavouriteEntry]) throws -> [FavouritesManager.FavouriteEntry] {
        FavouritesManager.migrating(entries, with: SongResolver(artist: try tracker()), identity: "t")
    }

    private func key(_ name: String, disc: String? = nil) -> String {
        FavouritesManager.key(artistSlug: "t", eraName: "Era", baseName: name, discriminator: disc)
    }

    @Test(arguments: [
        ("Dune [Clean]", "Dune"), ("Song [File 2]", "Song"), ("Song [OG]", "Song"), ("Song [Tagged]", "Song"),
        ("Song [Pre-Master]", "Song"), ("Song [V3?]", "Song"), ("Song [Demos]", "Song"),
        ("Song [Demo 4 - Piano]", "Song"), ("Dune [V77] [Clean]", "Dune"), ("💿 Neon Sign", "Neon Sign"),
        ("Nova Vale - Moon Tape", "Moon Tape")
    ] as [(String, String)])
    func `an old song name resolves to the current song`(old: String, current: String) throws {
        let migrated = try migrate([entry(old)])
        #expect(migrated.map(\.key) == [key(current)])
        #expect(migrated.map(\.songBaseName) == [current])
    }

    @Test func `a descriptive tag keeps two songs apart`() throws {
        let stored = [entry("Moon Tape [Music Video]")]
        #expect(try migrate(stored).map(\.key) == [key("Moon Tape [Music Video]")])
    }

    @Test func `a symbol-led placeholder follows its file to the renamed song`() throws {
        let old = SongVersion(name: "🎖️ ???", links: [pillows + "b6"])
        let migrated = try migrate([entry("🎖️ ???", snapshot: old)])
        #expect(migrated.map(\.key) == [key("Glass House")])
    }

    @Test func `placeholder file shapes the backend changed still match`() throws {
        let wrapped = SongVersion(name: "???", links: ["https://www.google.com/url?q=" + pillows + "b7&sa=D"])
        let linkless = SongVersion(name: "???", ogFilenames: ["keep.mp3"])
        let leadIn = SongVersion(name: "???", ogFilenames: ["#1: demo.mp3"])
        let freshKey7 = key("???", disc: pillows + "b7")
        let freshKeyOg = key("???", disc: "og:demo.mp3")
        #expect(try migrate([entry("???", snapshot: wrapped)]).map(\.key) == [freshKey7])
        #expect(try migrate([entry("???", snapshot: linkless)]).map(\.key) == [freshKey7])
        #expect(try migrate([entry("???", snapshot: leadIn)]).map(\.key) == [freshKeyOg])
    }

    @Test func `two stored names of one song fold into one favourite and a tap removes it`() throws {
        let migrated = try migrate([entry("Dune"), entry("Dune [Clean]")])
        #expect(migrated.map(\.key) == [key("Dune")])
        let tracked = try tracker().eras[0].allSongs.first { $0.baseName == "Dune" }
        let keys = FavouritesManager.favouriteKeys(for: try #require(tracked), identity: "t", eraName: "Era")
        #expect(FavouritesManager.removingMatches(migrated, keys: keys)?.isEmpty == true)
    }

    @Test func `current keys, other trackers and unknown songs are untouched, and a rerun changes nothing`() throws {
        let unknown = entry("No Such Song [Clean]")
        let current = entry("Neon Sign")
        let once = try migrate([unknown, current, entry("💿 Neon Sign")])
        #expect(once.map(\.key) == [unknown.key, current.key])
        #expect(try migrate(once).map(\.key) == once.map(\.key))
    }
}
