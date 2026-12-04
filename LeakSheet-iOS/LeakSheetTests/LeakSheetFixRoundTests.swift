import Foundation
import Testing

@testable import LeakSheet

private func version(
    _ name: String, tag: String? = nil, links: [String]? = nil, og: [String]? = nil
) -> SongVersion {
    SongVersion(name: name, versionTag: tag, ogFilenames: og, links: links)
}

// MARK: - Stored history keys

@MainActor
struct HistoryKeyMigrationTests {
    private let when = Date(timeIntervalSince1970: 1_000_000)

    private func recent(_ slug: String, _ key: String, _ v: SongVersion) -> ListeningHistory.RecentPlay {
        .init(id: "\(slug)::\(key)", artistSlug: slug, artistName: "T", eraName: "Era", eraArt: nil, version: v)
    }

    @Test func `a descriptive-tag song keeps its plays under the new key`() {
        let v = version("Moon Tape", tag: "V2, Music Video")
        let old = "era::moon tape::v2, music video"
        let new = ListeningHistory.versionKey(eraName: "Era", version: v)
        #expect(new == "era::moon tape [music video]::v2, music video")
        let snapshot = ListeningHistory.Snapshot(
            plays: ["t": [old: .init(count: 3, last: when)]], recent: [recent("t", old, v)]
        )
        let migrated = ListeningHistory.migrating(snapshot)
        #expect(migrated.plays["t"]?[new]?.count == 3)
        #expect(migrated.plays["t"]?[old] == nil)
        #expect(migrated.recent.map(\.id) == ["t::" + new])
    }

    @Test func `plays without a recent entry are re-keyed too`() {
        let old = "era::moon tape::music video"
        let migrated = ListeningHistory.migrating(.init(plays: ["t": [old: .init(count: 2, last: when)]], recent: []))
        #expect(migrated.plays["t"]?["era::moon tape [music video]::music video"]?.count == 2)
    }

    @Test func `a link-less placeholder takes its tally onto its own key`() {
        let a = version("???", og: ["moon_demo.mp3"])
        let b = version("???", og: ["nova_demo.mp3"])
        let old = "era::???::"
        let snapshot = ListeningHistory.Snapshot(
            plays: ["t": [old: .init(count: 3, last: when)]], recent: [recent("t", old, a)]
        )
        let migrated = ListeningHistory.migrating(snapshot)
        #expect(migrated.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: a)]?.count == 3)
        #expect(migrated.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: b)] == nil)
    }

    @Test func `keys that already follow the rule are untouched, and a second run changes nothing`() {
        let linked = version("???", links: ["https://pillows.su/f/abc123"])
        let plain = version("Moon Tape", tag: "V2")
        let a = version("???", og: ["moon_demo.mp3"])
        let snapshot = ListeningHistory.Snapshot(
            plays: ["t": [
                ListeningHistory.versionKey(eraName: "Era", version: linked): .init(count: 1, last: when),
                ListeningHistory.versionKey(eraName: "Era", version: plain): .init(count: 4, last: when),
                "era::???::": .init(count: 3, last: when),
                "era::moon tape::music video": .init(count: 2, last: when)
            ]],
            recent: [recent("t", "era::???::", a)]
        )
        let once = ListeningHistory.migrating(snapshot)
        let twice = ListeningHistory.migrating(once)
        #expect(once.plays == twice.plays)
        #expect(once.recent.map(\.id) == twice.recent.map(\.id))
        #expect(once.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: plain)]?.count == 4)
        #expect(once.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: linked)]?.count == 1)
    }
}

// MARK: - Favourite key version

struct FavouriteKeyVersionTests {
    private func entry(for song: Song, key: String) -> FavouritesManager.FavouriteEntry {
        FavouritesManager.FavouriteEntry(
            key: key, artistSlug: "t", artistName: "T", sourceUrl: nil, eraName: "Era", eraArt: nil,
            songBaseName: song.baseName, songVersionCount: song.versions.count, badge: nil,
            addedAt: Date(timeIntervalSince1970: 1), primaryVersion: song.bestPlayableVersion ?? song.primary,
            primaryVersionName: nil, primaryVersionTag: nil, links: nil, quality: nil, availableLength: nil,
            notes: nil, trackLength: nil, leakDate: nil
        )
    }

    @Test func `migration and lookup read the key from the same version`() {
        let a = version("???", og: ["moon_demo.mp3"])
        let b = version("???", links: ["https://pillows.su/f/abc123"])
        let song = Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil)
        let lookup = FavouritesManager.key(
            artistSlug: "t", eraName: "Era", baseName: "???",
            discriminator: FavouritesManager.discriminator(for: song)
        )
        let stored = entry(for: song, key: "t::era::???")  // saved before the discriminator existed
        let migrated = FavouritesManager.migratingPlaceholderKeys([stored])
        #expect(migrated[0].key == lookup)
    }

    @Test func `the key version does not move with the displayed set`() {
        let a = version("???", og: ["moon_demo.mp3"])
        let b = version("???", links: ["https://pillows.su/f/abc123"])
        let song = Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil)
        let filtered = Song(
            baseName: "???", songKey: nil, versions: [a], badge: nil, unfilteredVersions: [a, b]
        )
        #expect(FavouritesManager.discriminator(for: song) == FavouritesManager.discriminator(for: filtered))
    }
}

// MARK: - Name-only tags

struct NameOnlyTagTests {
    @Test(arguments: [
        ("Moon Tape [V2]", "Moon Tape"), ("Moon Tape [V2] [Music Video]", "Moon Tape [Music Video]"),
        ("Moon Tape [v2-v3]", "Moon Tape"), ("Moon Tape [Demo 3 - Piano]", "Moon Tape"),
        ("[V2] Moon Tape", "Moon Tape"), ("Moon [Tape]", "Moon [Tape]")
    ] as [(String, String)])
    func `a tag only the name carries is read like the backend does`(name: String, expected: String) {
        #expect(version(name).derivedBaseName == expected)
    }
}

// MARK: - Placeholder favourites survive data changes

struct PlaceholderFavouriteStabilityTests {
    private let mega = "https://mega.nz/file/abc#key"

    private func storedKey(_ v: SongVersion) -> String {
        FavouritesManager.key(
            artistSlug: "t", eraName: "Era", baseName: "???", discriminator: FavouritesManager.discriminator(for: v)
        )
    }

    private func isFavourited(_ song: Song, stored: String) -> Bool {
        FavouritesManager.favouriteKeys(for: song, identity: "t", eraName: "Era").contains(stored)
    }

    private func entry(_ key: String) -> FavouritesManager.FavouriteEntry {
        FavouritesManager.FavouriteEntry(
            key: key, artistSlug: "t", artistName: "T", sourceUrl: nil, eraName: "Era", eraArt: nil,
            songBaseName: "???", songVersionCount: 1, badge: nil, addedAt: Date(timeIntervalSince1970: 1),
            primaryVersion: nil, primaryVersionName: nil, primaryVersionTag: nil, links: nil, quality: nil,
            availableLength: nil, notes: nil, trackLength: nil, leakDate: nil
        )
    }

    private let a = SongVersion(name: "???", ogFilenames: ["moon_demo.mp3"])
    private let b = SongVersion(name: "???", quality: "Lossless", links: ["https://pillows.su/f/abc123"])

    @Test func `saved under a filter with another version stored, the heart stays`() {
        let stored = storedKey(a)  // keyVersion would pick b
        let song = Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil)
        #expect(isFavourited(song, stored: stored))
        let filtered = Song(baseName: "???", songKey: nil, versions: [b], badge: nil, unfilteredVersions: [a, b])
        #expect(isFavourited(filtered, stored: stored))
    }

    @Test func `a multi-version placeholder with nothing playable keeps the heart`() {
        let low = SongVersion(name: "???", quality: "Low Quality", links: [mega])
        let high = SongVersion(name: "???", quality: "Lossless", links: ["https://exoshare.org/f/abc"])
        let song = Song(baseName: "???", songKey: nil, versions: [low, high], badge: nil)
        #expect(song.keyVersion?.quality == "Lossless")
        #expect(isFavourited(song, stored: storedKey(low)))
        #expect(isFavourited(song, stored: storedKey(high)))
    }

    @Test func `a better version added after saving keeps the heart`() {
        let stored = storedKey(a)
        let later = Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil)
        #expect(isFavourited(later, stored: stored))
    }

    @Test func `reordered versions keep the heart`() {
        let stored = storedKey(b)
        #expect(isFavourited(Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil), stored: stored))
        #expect(isFavourited(Song(baseName: "???", songKey: nil, versions: [b, a], badge: nil), stored: stored))
    }

    @Test func `a sibling placeholder song is not favourited`() {
        let other = SongVersion(name: "???", ogFilenames: ["nova_demo.mp3"])
        let song = Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil)
        #expect(!isFavourited(song, stored: storedKey(other)))
    }

    @Test func `a titled song keeps its plain key`() {
        let v = SongVersion(name: "Moon Tape", links: ["https://pillows.su/f/abc123"])
        let song = Song(baseName: "Moon Tape", songKey: "moon tape", versions: [v], badge: nil)
        #expect(FavouritesManager.favouriteKeys(for: song, identity: "t", eraName: "Era") == ["t::era::moon tape"])
    }

    @Test func `a tap removes the stored entry and never adds a second`() {
        let stored = entry(storedKey(a))
        let song = Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil)
        let keys = FavouritesManager.favouriteKeys(for: song, identity: "t", eraName: "Era")
        #expect(FavouritesManager.removingMatches([stored], keys: keys)?.isEmpty == true)
        #expect(FavouritesManager.removingMatches([entry("t::era::moon tape")], keys: keys) == nil)
    }

    @Test func `new saves use the best version, playable or not`() {
        let low = SongVersion(name: "???", quality: "Low Quality", links: [mega])
        let high = SongVersion(name: "???", quality: "Lossless", links: ["https://exoshare.org/f/abc"])
        #expect(Song(baseName: "???", songKey: nil, versions: [low, high], badge: nil).keyVersion?.quality == "Lossless")
    }
}

// MARK: - Shared link-less tally

@MainActor
struct SharedTallyTests {
    private let when = Date(timeIntervalSince1970: 1_000_000)

    private func recent(_ v: SongVersion) -> ListeningHistory.RecentPlay {
        .init(id: "t::era::???::", artistSlug: "t", artistName: "T", eraName: "Era", eraArt: nil, version: v)
    }

    @Test func `two recent siblings on the shared key get no invented plays`() {
        let a = SongVersion(name: "???", ogFilenames: ["moon_demo.mp3"])
        let b = SongVersion(name: "???", ogFilenames: ["nova_demo.mp3"])
        let migrated = ListeningHistory.migrating(.init(
            plays: ["t": ["era::???::": .init(count: 5, last: when)]], recent: [recent(a), recent(b)]
        ))
        #expect(migrated.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: a)] == nil)
        #expect(migrated.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: b)] == nil)
    }

    @Test func `one recent sibling claims the shared tally`() {
        let a = SongVersion(name: "???", ogFilenames: ["moon_demo.mp3"])
        let migrated = ListeningHistory.migrating(.init(
            plays: ["t": ["era::???::": .init(count: 5, last: when)]], recent: [recent(a)]
        ))
        #expect(migrated.plays["t"]?[ListeningHistory.versionKey(eraName: "Era", version: a)]?.count == 5)
    }
}

// MARK: - Version-level favourites resolve the owning song

struct VersionLevelFavouriteTests {
    private let a = SongVersion(name: "???", ogFilenames: ["moon_demo.mp3"])
    private let b = SongVersion(name: "???", quality: "Lossless", links: ["https://pillows.su/f/abc123"])

    private func storedKey(_ v: SongVersion) -> String {
        FavouritesManager.key(
            artistSlug: "t", eraName: "Era", baseName: "???", discriminator: FavouritesManager.discriminator(for: v)
        )
    }

    private func entry(_ key: String) -> FavouritesManager.FavouriteEntry {
        FavouritesManager.FavouriteEntry(
            key: key, artistSlug: "t", artistName: "T", sourceUrl: nil, eraName: "Era", eraArt: nil,
            songBaseName: "???", songVersionCount: 1, badge: nil, addedAt: Date(timeIntervalSince1970: 1),
            primaryVersion: nil, primaryVersionName: nil, primaryVersionTag: nil, links: nil, quality: nil,
            availableLength: nil, notes: nil, trackLength: nil, leakDate: nil
        )
    }

    private var group: [String?] {
        FavouritesManager.favouriteDiscriminators(for: Song(baseName: "???", songKey: nil, versions: [a, b], badge: nil))
    }

    @Test func `a placeholder favourited via B shows the heart for A and a tap removes it`() {
        let stored = entry(storedKey(b))
        let keys = FavouritesManager.favouriteKeys(forVersion: a, siblings: group, identity: "t", eraName: "Era")
        #expect(keys.contains(stored.key))
        #expect(FavouritesManager.removingMatches([stored], keys: keys)?.isEmpty == true)
    }

    @Test func `with the song unknown a version only matches its own key`() {
        let keys = FavouritesManager.favouriteKeys(forVersion: a, siblings: nil, identity: "t", eraName: "Era")
        #expect(keys == [storedKey(a)])
    }

    @Test func `an unfavourited tap adds under the song's key version, once`() {
        let keys = FavouritesManager.favouriteKeys(forVersion: a, siblings: group, identity: "t", eraName: "Era")
        #expect(keys.first == storedKey(b))  // b is the key version: lossless and playable
        #expect(FavouritesManager.removingMatches([], keys: keys) == nil)
    }

    @Test func `a titled song's version path is unchanged`() {
        let v = SongVersion(name: "Moon Tape", versionTag: "V2", links: ["https://pillows.su/f/abc123"])
        let keys = FavouritesManager.favouriteKeys(forVersion: v, siblings: nil, identity: "t", eraName: "Era")
        #expect(keys == ["t::era::moon tape"])
        let withGroup = FavouritesManager.favouriteKeys(
            forVersion: v, siblings: ["x", "y"], identity: "t", eraName: "Era"
        )
        #expect(withGroup == keys)
    }

    @Test @MainActor func `the owner index maps every version of a placeholder song to its group`() throws {
        let json = """
        {"name": "T", "slug": "t", "eras": [{"name": "Era", "sections": [{"name": "S", "songs": [
          {"base_name": "???", "versions": [
            {"name": "???", "og_filenames": ["moon_demo.mp3"]},
            {"name": "???", "links": ["https://pillows.su/f/abc123"], "quality": "Lossless"}]},
          {"base_name": "Moon Tape", "versions": [{"name": "Moon Tape", "links": ["https://pillows.su/f/zzz999"]}]}
        ]}]}]}
        """
        let artist = try JSONDecoder().decode(Artist.self, from: Data(json.utf8))
        let owners = SongResolver(artist: artist).owners
        #expect(owners.count == 3)
        let versions = artist.eras[0].allSongs[0].versions
        let first = try #require(owners[versions[0].ownerKey(era: "Era")])
        #expect(first.discriminators.count == 2)
        #expect(first.discriminators.first == "https://pillows.su/f/abc123")
        #expect(owners[versions[1].ownerKey(era: "Era")]?.discriminators == first.discriminators)
    }
}
