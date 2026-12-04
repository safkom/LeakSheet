import Foundation
import Testing

@testable import LeakSheet

private func tracker(_ songs: String) throws -> Artist {
    let json = """
    {"name": "T", "slug": "t", "eras": [{"name": "Era", "sections": [{"name": "S", "songs": [\(songs)]}]}]}
    """
    return try JSONDecoder().decode(Artist.self, from: Data(json.utf8))
}

// MARK: - N1: a key two songs claim is ambiguous

@MainActor
struct AmbiguousOwnerTests {
    private let json = """
    {"base_name": "???", "versions": [{"name": "???"}]},
    {"base_name": "???", "versions": [{"name": "???"}, {"name": "???", "links": ["https://pillows.su/f/n1"]}]},
    {"base_name": "Moon Tape", "versions": [{"name": "Moon Tape"}]},
    {"base_name": "Moon Tape [Clean]", "versions": [{"name": "Moon Tape"}]}
    """

    @Test func `a version two songs both hold has no owner, never the last one`() throws {
        let artist = try tracker(json)
        let resolver = SongResolver(artist: artist)
        let songs = artist.eras[0].allSongs
        #expect(resolver.owners[songs[0].versions[0].ownerKey(era: "Era")] == nil)
        #expect(resolver.baseName(of: songs[0].versions[0], era: "Era") == nil)
        #expect(resolver.baseName(of: songs[2].versions[0], era: "Era") == nil)
    }

    @Test func `an unambiguous version of the same tracker still resolves`() throws {
        let artist = try tracker(json)
        let resolver = SongResolver(artist: artist)
        let linked = artist.eras[0].allSongs[1].versions[1]
        #expect(resolver.baseName(of: linked, era: "Era") == "???")
        #expect(resolver.owners[linked.ownerKey(era: "Era")]?.discriminators.count == 2)
    }

    @Test func `the view model's index drops the same ambiguous key`() throws {
        let artist = try tracker(json)
        let vm = ArtistViewModel(artist: artist)
        let songs = artist.eras[0].allSongs
        #expect(vm.versionOwners[songs[2].versions[0].ownerKey(era: "Era")] == nil)
        #expect(vm.versionOwners[songs[1].versions[1].ownerKey(era: "Era")] == "???")
    }
}

// MARK: - N2: the load path is cheap

@MainActor
struct LoadPathCostTests {
    private func bigTracker() throws -> Artist {
        var songs: [String] = []
        for i in 0..<2000 {
            let versions = (0..<5).map { v in
                #"{"name": "Song \#(i) [Demo \#(v)]", "version_tag": "V\#(v)", "links": ["https://pillows.su/f/\#(i)x\#(v)"]}"#
            }
            songs.append(#"{"base_name": "Song \#(i)", "versions": [\#(versions.joined(separator: ","))]}"#)
        }
        return try tracker(songs.joined(separator: ","))
    }

    @Test func `with nothing stored the load path builds only the owner index, fast`() throws {
        let artist = try bigTracker()
        let start = ContinuousClock.now
        let resolver = SongResolver(artist: artist)
        let favourites = FavouritesManager.migrating([], with: resolver, identity: "t")
        let history = ListeningHistory.migrating(
            .init(plays: [:], recent: []), with: resolver, artistSlug: "t"
        )
        let elapsed = ContinuousClock.now - start
        print("LOADPATH-SECONDS", elapsed)
        #expect(favourites.isEmpty && history.plays.isEmpty)
        #expect(!resolver.isIndexBuilt)
        #expect(elapsed < .milliseconds(500))
    }
}

// MARK: - N3: a claimed shared tally moves

@MainActor
struct SharedTallyMoveTests {
    private let when = Date(timeIntervalSince1970: 1_000_000)

    @Test func `a lone claimant takes the tally, the shared key is gone, and a second launch changes nothing`() throws {
        let artist = try tracker(#"{"base_name": "???", "versions": [{"name": "???", "og_filenames": ["moon_demo.mp3"]}]}"#)
        let fresh = artist.eras[0].allSongs[0].versions[0]
        let new = ListeningHistory.versionKey(eraName: "Era", version: fresh)
        let old = SongVersion(name: "???", ogFilenames: ["moon_demo.mp3"])
        let snapshot = ListeningHistory.Snapshot(
            plays: ["t": ["era::???::": .init(count: 5, last: when)]],
            recent: [.init(id: "t::era::???::", artistSlug: "t", artistName: "T", eraName: "Era", eraArt: nil, version: old)]
        )
        let once = ListeningHistory.migrating(snapshot, with: SongResolver(artist: artist), artistSlug: "t")
        #expect(once.plays["t"]?[new]?.count == 5)
        #expect(once.plays["t"]?["era::???::"] == nil)
        #expect(once.recent.map(\.id) == ["t::" + new])
        let twice = ListeningHistory.migrating(once, with: SongResolver(artist: artist), artistSlug: "t")
        #expect(twice.plays == once.plays)
        #expect(twice.recent.map(\.id) == once.recent.map(\.id))
    }
}

// MARK: - N6: recents name the song, not the joined row

@MainActor
struct RecentNameTests {
    @Test func `a joined version shows its song's title and dedupes with it`() throws {
        let artist = try tracker(#"{"base_name": "Moon Tape", "versions": [{"name": "Nova Vale - Moon Tape", "links": ["https://pillows.su/f/r1"]}]}"#)
        let version = artist.eras[0].allSongs[0].versions[0]
        let resolver = SongResolver(artist: artist)
        #expect(resolver.baseName(of: version, era: "Era") == "Moon Tape")
        let plain = SongVersion(name: "Elsewhere")
        #expect(resolver.baseName(of: plain, era: "Era") == nil)
    }
}
