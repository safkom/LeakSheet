import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct SongPageTests {
    func version(
        _ name: String, _ tag: String?, _ links: [String] = [], length: String? = nil, alts: [String]? = nil
    ) -> SongVersion {
        SongVersion(
            name: name, versionTag: tag, altTitles: alts, trackLength: length,
            links: links.map { "https://pillows.su/f/\($0)" }
        )
    }

    func song(_ versions: [SongVersion], evolution: Int?, order: [Int]? = nil) -> Song {
        Song(
            baseName: versions[0].name, songKey: Song.nameKey(versions[0].name), versions: versions, badge: nil,
            evolution: evolution, evolutionOrder: order
        )
    }

    func era(_ name: String, _ songs: [Song]) -> Era {
        Era(
            name: name, altNames: nil, description: nil, timeline: nil, artUrl: "\(name).jpg",
            sections: [Section(name: "", group: nil, songs: songs)], songCount: nil, versionCount: nil
        )
    }

    func entry(
        _ name: String, _ row: Int, era: String = "Glass Season", evolution: Int? = nil, tab: String = "stems",
        links: [String] = []
    ) -> MiscEntry {
        MiscEntry(
            eraName: era, rowIndex: row, name: name, notes: nil, entryType: nil, date: nil, length: nil,
            available: nil, quality: nil, streaming: nil, links: links.map { "https://pillows.su/f/\($0)" },
            sourceTab: tab, evolution: evolution
        )
    }

    func nova(evolution: Int? = 0, other: Int? = 1, v5Length: String? = "3:44") -> Artist {
        Artist(
            name: "Nova", slug: "nova", sourceUrl: nil,
            eras: [
                era("First Light", [
                    song([
                        version("Paper Lantern", "V1", alts: ["Tin Roof"]),
                        version("Paper Lantern", "V2", ["p2"], length: "1:04"),
                        version("Paper Lantern", "V4", ["p4"], length: "3:10")
                    ], evolution: evolution, order: evolution.map { _ in [0, 1, 3] })
                ]),
                era("Glass Season", [
                    song([
                        version("Tin Roof", "V3", ["t3", "t3b"], length: "3:02", alts: ["Paper Lantern"]),
                        version("TIN ROOF", "V5", ["t5"], length: v5Length)
                    ], evolution: evolution, order: evolution.map { _ in [2, 4] }),
                    song([version("Quiet Song", nil)], evolution: other, order: other.map { _ in [0] })
                ])
            ],
            trackerStats: nil, notices: nil, totalSongs: nil, totalVersions: nil,
            tabs: [
                TabSection(kind: "misc", name: "Misc", entries: [entry("Interview", 0, tab: "misc")]),
                TabSection(kind: "stems", name: "🎹 Stems", entries: [
                    entry("Tin Roof [Stems]", 0, evolution: evolution, links: ["s0"]),
                    entry("Beat 1", 1, links: ["s1"]),
                    entry("Paper Lantern [Acapella]", 2, era: "First Light", evolution: evolution),
                    entry("Tin Roof [Drums]", 3, evolution: evolution, links: ["s3"]),
                    entry("Tin Roof", 4, evolution: evolution, links: ["t3b"])
                ]),
                TabSection(kind: "music_videos", name: "Music Videos", entries: [
                    entry("Tin Roof [Music Video]", 0, evolution: evolution, tab: "music_videos")
                ]),
                TabSection(kind: "fakes", name: "Fakes", entries: [entry("Tin Roof", 0, tab: "fakes", links: ["f0"])])
            ]
        )
    }

    func payload(_ name: String, _ tag: String?, of artist: Artist) -> SongDetailPayload {
        for era in artist.eras {
            for song in era.allSongs {
                if let version = song.versions.first(where: { $0.name == name && $0.versionTag == tag }) {
                    return SongDetailPayload(
                        song: song, version: version, artistName: artist.name, artistSlug: artist.slug,
                        eraName: era.name, eraArt: era.artUrl
                    )
                }
            }
        }
        fatalError("no such version")
    }

    func payload(
        tab: Int, row: Int, of artist: Artist, change: (MiscEntry) -> MiscEntry = { $0 }
    ) -> SongDetailPayload {
        let entry = change(artist.tabs![tab].entries[row])
        return SongDetailPayload(
            song: nil, version: entry.asSongVersion, artistName: artist.name, artistSlug: artist.slug,
            eraName: entry.eraName, eraArt: "\(entry.eraName).jpg", entry: entry
        )
    }

    func page(_ payload: SongDetailPayload, in artist: Artist) -> SongPage {
        ArtistViewModel(artist: artist).songPage(for: payload)
    }

    func tags(_ page: SongPage) -> [String] { page.rows.map { $0.entry.version.versionTag ?? "-" } }

    func opened(_ page: SongPage) -> SongPage.Entry? {
        (page.rows.map(\.entry) + [page.card].compactMap(\.self)).first { $0.id == page.openedID }
    }

    func label(_ payload: SongDetailPayload, in artist: Artist) -> String? {
        let page = page(payload, in: artist)
        return page.playLabel(open: page.openedID, locale: english)
    }

    let english = Locale(identifier: "en_US")

    @Test func `an era heading stands above each run of versions`() {
        let nova = nova()
        let page = page(payload("Tin Roof", "V3", of: nova), in: nova)
        #expect(tags(page) == ["V1", "V2", "V3", "V4", "V5"])
        #expect(page.rows.map(\.eraHeading) == ["First Light", nil, "Glass Season", "First Light", "Glass Season"])
        #expect(page.card == nil)
    }

    @Test func `the summary counts versions, titles and eras`() {
        let nova = nova()
        #expect(page(payload("Tin Roof", "V3", of: nova), in: nova).summary == "5 versions · 2 titles · 2 eras")
        #expect(page(payload("Quiet Song", nil, of: nova), in: nova).summary == "1 version")
    }

    @Test(arguments: [("Paper Lantern", "V1"), ("Tin Roof", "V3"), ("Paper Lantern", "V4"), ("TIN ROOF", "V5")])
    func `the page opens on the version that was tapped`(name: String, tag: String) {
        let nova = nova()
        #expect(opened(page(payload(name, tag, of: nova), in: nova))?.version.versionTag == tag)
    }

    @Test func `the whole evolution plays in order with each era's own art`() {
        let nova = nova()
        let page = page(payload("TIN ROOF", "V5", of: nova), in: nova)
        let items = page.evolutionPlayback(artistName: "Nova", artistSlug: "nova")
        #expect(items.map(\.version.versionTag) == ["V2", "V3", "V4", "V5"])
        #expect(items.map(\.eraName) == ["First Light", "Glass Season", "First Light", "Glass Season"])
        #expect(items.map(\.artUrl) == items.map { "\($0.eraName).jpg" })
        #expect(items.allSatisfy { $0.artistName == "Nova" && $0.artistSlug == "nova" })
    }

    @Test func `the play label counts playable versions and their length`() {
        let nova = nova()
        let tapped = payload("Tin Roof", "V3", of: nova)
        #expect(label(tapped, in: nova) == "Play evolution · 4 versions, 11 min")
        #expect(label(payload("Quiet Song", nil, of: nova), in: nova) == nil)
        for length in [nil, "?:??", "0:00"] as [String?] {
            let partial = self.nova(v5Length: length)
            #expect(label(payload("Tin Roof", "V3", of: partial), in: partial)
                == "Play evolution · 4 versions")
        }
        let long = self.nova(v5Length: "1:00:00")
        #expect(label(payload("Tin Roof", "V3", of: long), in: long)
            == "Play evolution · 4 versions, 1 hr, 7 min")
    }

    @Test func `one playable version is a plain Play`() {
        let single = SongDetailPayload(
            song: nil, version: version("Loose Song", "V1", ["l"]), artistName: "Nova", artistSlug: nil,
            eraName: "First Light", eraArt: nil
        )
        let page = SongPage(strip: VersionStrip(ownVersionsOf: single), payload: single)
        #expect(page.playLabel(open: page.openedID, locale: english) == "Play")
        #expect(page.rows.map(\.eraHeading) == ["First Light"])
    }

    @Test func `a row plays the chosen source and queues its own song and era`() throws {
        let nova = nova()
        var page = page(payload("Tin Roof", "V3", of: nova), in: nova)
        let entry = try #require(opened(page))
        page.choose("https://pillows.su/f/t3b", for: entry.id)
        let (items, start) = page.playback(from: entry, artistName: "Nova", artistSlug: "nova")
        #expect(items.map(\.version.versionTag) == ["V3", "V5"])
        #expect(start == 0)
        #expect(items[0].version.streamableLink == "https://pillows.su/f/t3b")
        #expect(items[1].version.streamableLink == "https://pillows.su/f/t5")
    }

    @Test func `a version the tracker no longer lists is shown on a card`() throws {
        let nova = nova()
        let gone = SongDetailPayload(
            song: nil, version: version("Tin Roof", "V9", ["gone"]), artistName: "Nova", artistSlug: "nova",
            eraName: "Glass Season", eraArt: nil
        )
        let page = page(gone, in: nova)
        #expect(tags(page) == ["V1", "V2", "V3", "V4", "V5"])
        #expect(page.card?.version.versionTag == "V9")
        #expect(page.cardHeading == nil)
        #expect(page.openedID == page.card?.id)
        let card = try #require(page.card)
        let (items, start) = page.playback(from: card, artistName: "Nova", artistSlug: "nova")
        #expect(items.map(\.version.versionTag) == ["V9"])
        #expect(start == 0)
    }

    @Test func `related groups follow the tabs and leave out fakes`() {
        let nova = nova()
        let groups = ArtistViewModel(artist: nova).relatedGroups(for: payload("Paper Lantern", "V1", of: nova))
        #expect(groups.map(\.name) == ["🎹 Stems", "Music Videos"])
        #expect(groups.map(\.entries.count) == [4, 1])
        #expect(groups[0].entries.map(\.rowIndex) == [0, 2, 3, 4])
        #expect(ArtistViewModel(artist: nova).relatedGroups(for: payload("Quiet Song", nil, of: nova)).isEmpty)
    }

    @Test func `related groups are empty without numbers`() {
        let old = nova(evolution: nil, other: nil)
        #expect(ArtistViewModel(artist: old).relatedGroups(for: payload("Tin Roof", "V3", of: old)).isEmpty)
    }

    @Test func `an entry with a version's link opens that version`() {
        let nova = nova()
        let page = page(payload(tab: 1, row: 4, of: nova), in: nova)
        #expect(page.card == nil)
        #expect(opened(page)?.version.versionTag == "V3")
    }

    @Test func `a matched entry sits on a card above its song's timeline`() {
        let nova = nova()
        let tapped = payload(tab: 1, row: 0, of: nova)
        let page = page(tapped, in: nova)
        #expect(page.card?.version.name == "Tin Roof [Stems]")
        #expect(page.cardHeading == "🎹 Stems")
        #expect(page.openedID == page.card?.id)
        #expect(tags(page) == ["V1", "V2", "V3", "V4", "V5"])
        #expect(page.playLabel(open: page.openedID, locale: english) == "Play evolution · 4 versions, 11 min")
        #expect(ArtistViewModel(artist: nova).relatedGroups(for: tapped).count == 2)
    }

    @Test func `a fake sits on a card, found by title`() {
        let nova = nova()
        let page = page(payload(tab: 3, row: 0, of: nova), in: nova)
        #expect(page.cardHeading == "Fakes")
        #expect(page.openedID == page.card?.id)
        #expect(tags(page) == ["V1", "V2", "V3", "V4", "V5"])
        #expect(!page.evolutionPlayback(artistName: "Nova", artistSlug: "nova").contains {
            $0.version.links == ["https://pillows.su/f/f0"]
        })
    }

    @Test func `an unmatched entry stands alone`() {
        let nova = nova()
        let page = page(payload(tab: 1, row: 1, of: nova), in: nova)
        #expect(page.rows.isEmpty)
        #expect(page.card?.version.name == "Beat 1")
        #expect(page.cardHeading == "🎹 Stems")
        #expect(page.playLabel(open: page.openedID, locale: english) == "Play")
        #expect(page.summary == "Glass Season")
    }

    @Test func `an entry from an old response uses the current tracker's number`() {
        let nova = nova()
        let stale = payload(tab: 1, row: 0, of: nova) { self.entry($0.name, 0, evolution: 1, links: ["s0"]) }
        #expect(tags(page(stale, in: nova)) == ["V1", "V2", "V3", "V4", "V5"])
        let removed = payload(tab: 1, row: 0, of: nova) { _ in self.entry("Lost Drums", 77, evolution: 1) }
        #expect(page(removed, in: nova).rows.isEmpty)
    }

    @Test func `linked songs list each song once and leave out the open one`() {
        let artist = Artist(
            name: "Nova", slug: "nova", sourceUrl: nil,
            eras: [
                era("First Light", [
                    song([version("Tin Roof", "V1"), version("Tin Roof", "V2")], evolution: 0, order: [0, 1]),
                    song([version("Lantern Interlude", nil, alts: ["Tin Roof"])], evolution: nil),
                    song([version("Medley", "V1", alts: ["Tin Roof"])], evolution: 1, order: [0])
                ]),
                era("Glass Season", [
                    song([version("Big Medley", "V3", alts: ["Tin Roof"])], evolution: 1, order: [1]),
                    song([version("Quiet Song", nil)], evolution: nil)
                ])
            ],
            trackerStats: nil, notices: nil, totalSongs: nil, totalVersions: nil, tabs: nil
        )
        let linked = ArtistViewModel(artist: artist).linkedSongs(for: payload("Tin Roof", "V1", of: artist))
        #expect(linked.map(\.version.name) == ["Lantern Interlude", "Medley"])
        #expect(linked.map(\.eraName) == ["First Light", "First Light"])
        #expect(Set(linked.map(\.id)).count == 2)
    }

    @Test func `a refreshed tracker keeps the open version and its chosen source`() {
        let nova = nova()
        let old = page(payload("Tin Roof", "V3", of: nova), in: nova)
        let opened = old.rows[1].entry
        let same = old.open(opened.version, id: opened.id, eraName: opened.eraName)
        #expect(same.entry.id == opened.id)
        #expect(same.version == opened.version)

        let moved = old.open(opened.version, id: "gone", eraName: opened.eraName)
        #expect(moved.entry.id == opened.id)

        let chosen = old.rows[2].entry.version.playing("https://pillows.su/f/t3b")
        let kept = old.open(chosen, id: nil, eraName: "Glass Season")
        #expect(kept.version.streamableLink == "https://pillows.su/f/t3b")

        let unknown = version("Lost Song", "V1").playing("https://pillows.su/f/zzz")
        let fallback = old.open(unknown, id: nil, eraName: "Glass Season")
        #expect(fallback.entry.id == old.openedID)
        #expect(fallback.version == fallback.entry.version)
    }

    @Test func `a closed row is read out in one line`() {
        let full = SongVersion(
            name: "Tin Roof", versionTag: "V3", badge: "best", notes: "New beat.\nOpen outro.", trackLength: "3:02",
            availableLength: "Full", quality: "Lossless", links: ["https://pillows.su/f/t3"]
        )
        let spoken = { (version: SongVersion) in
            SongPage.Entry(version: version, song: nil, eraName: "Glass Season", eraArt: nil).spokenSummary
        }
        #expect(spoken(full) == "V3, Tin Roof, Best Of, 3:02, Lossless, Full, New beat.; Open outro.")
        #expect(spoken(version("Quiet Song", nil)) == "Quiet Song, no audio")
    }

    @Test func `a version without extra details has no file page`() {
        #expect(!version("Paper Lantern", "V1").hasFileDetails)
        #expect(version("Paper Lantern", "V1", ["a"]).hasFileDetails)
        #expect(version("Paper Lantern", "V1", alts: ["Tin Roof"]).hasFileDetails)
        #expect(SongVersion(name: "A", ogFilename: "a.wav").hasFileDetails)
        #expect(SongVersion(name: "A", samples: ["B"]).hasFileDetails)
        #expect(SongVersion(name: "A", streaming: true).hasFileDetails)
        #expect(!SongVersion(name: "A", streaming: false).hasFileDetails)
        #expect(SongVersion(name: "A", links: ["https://example.org/post"]).hasFileDetails)
        #expect(SongVersion(name: "A", recordingLocation: "Oslo").hasFileDetails)
        #expect(SongVersion(name: "A", type: "Demo").hasFileDetails)
        #expect(!SongVersion(name: "A", type: "N/A").hasFileDetails)
        #expect(SongVersion(name: "A", sources: [SourceRef(label: "Proof", url: "https://example.org")]).hasFileDetails)
    }

    @Test func `playing a tab entry queues the playable ones of its list`() throws {
        let stems = try #require(nova().tabs?[1].entries)
        let play = { (row: Int) in
            stems.playback(from: stems[row], artistName: "Nova", artistSlug: "nova") { "\($0).jpg" }
        }
        let playback = try #require(play(3))
        #expect(playback.items.map(\.version.name) == ["Tin Roof [Stems]", "Beat 1", "Tin Roof [Drums]", "Tin Roof"])
        #expect(playback.start == 2)
        #expect(playback.items[0].artUrl == "Glass Season.jpg")
        #expect(play(2) == nil)
    }
}
