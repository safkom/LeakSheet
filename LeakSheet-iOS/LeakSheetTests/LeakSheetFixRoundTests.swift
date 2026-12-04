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
