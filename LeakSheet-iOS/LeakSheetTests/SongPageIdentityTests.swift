import Foundation
import Testing

@testable import LeakSheet

extension SongPageTests {
    @Test func `a chosen source is kept for every way to play it`() throws {
        let nova = nova()
        var page = page(payload("Tin Roof", "V3", of: nova), in: nova)
        let (third, fifth) = (page.rows[2].entry, page.rows[4].entry)
        page.choose("https://pillows.su/f/t3b", for: third.id)
        #expect(page.version(of: third).streamableLink == "https://pillows.su/f/t3b")
        #expect(page.version(of: fifth) == fifth.version)
        let all = page.evolutionPlayback(artistName: "Nova", artistSlug: "nova")
        #expect(all.map(\.version.streamableLink) == ["p2", "t3b", "p4", "t5"].map { "https://pillows.su/f/\($0)" })
        let fromFifth = page.playback(from: fifth, artistName: "Nova", artistSlug: "nova").items
        #expect(fromFifth.first?.version.streamableLink == "https://pillows.su/f/t3b")
        page.choose("https://pillows.su/f/gone", for: third.id)
        #expect(page.version(of: third) == third.version)
    }

    @Test func `with one playable version Play takes the open one, or names the other`() throws {
        let artist = Artist(
            name: "Nova", slug: "nova", sourceUrl: nil,
            eras: [era("First Light", [
                song([version("Tin Roof", "V1"), version("Tin Roof", "V2", ["t2"])], evolution: 0, order: [0, 1]),
                song([version("Quiet Song", nil)], evolution: 1, order: [0])
            ])],
            trackerStats: nil, notices: nil, totalSongs: nil, totalVersions: nil,
            tabs: [TabSection(kind: "stems", name: "Stems", entries: [
                entry("Tin Roof [Stems]", 0, era: "First Light", evolution: 0, links: ["s0"]),
                entry("Tin Roof [Drums]", 1, era: "First Light", evolution: 0),
                entry("Quiet Song [Stems]", 2, era: "First Light", evolution: 1, links: ["q0"])
            ])]
        )
        let stem = page(payload(tab: 0, row: 0, of: artist), in: artist)
        #expect(stem.playLabel(open: stem.openedID) == "Play")
        #expect(stem.single(open: stem.openedID)?.id == stem.card?.id)
        #expect(stem.single(open: stem.rows[1].id)?.version.versionTag == "V2")
        #expect(stem.playLabel(open: stem.rows[1].id) == "Play")
        #expect(stem.playLabel(open: stem.rows[0].id) == "Play V2")
        #expect(stem.single(open: stem.rows[0].id)?.version.versionTag == "V2")

        let silent = page(payload(tab: 0, row: 1, of: artist), in: artist)
        #expect(silent.playLabel(open: silent.openedID) == "Play V2")

        let onlyStem = page(payload(tab: 0, row: 2, of: artist), in: artist)
        #expect(onlyStem.playLabel(open: onlyStem.openedID) == "Play")
        #expect(onlyStem.playLabel(open: onlyStem.rows[0].id) == "Play Quiet Song [Stems]")

        let nova = nova()
        let evolution = page(payload("Tin Roof", "V3", of: nova), in: nova)
        #expect(evolution.single(open: evolution.openedID) == nil)
    }

    @Test func `a version that gained or lost a link is not shown twice`() {
        let nova = nova()
        let saved = SongDetailPayload(
            song: nil, version: version("Tin Roof", "V3"), artistName: "Nova", artistSlug: "nova",
            eraName: "Glass Season", eraArt: nil
        )
        let page = page(saved, in: nova)
        #expect(page.card == nil)
        #expect(opened(page)?.version.versionTag == "V3")
        let reopened = page.open(version("TIN ROOF", "V5"), id: "gone", eraName: "Glass Season")
        #expect(reopened.entry.version.versionTag == "V5")
    }

    @Test func `an entry without audio does not open a version with the same name`() {
        let artist = Artist(
            name: "Nova", slug: "nova", sourceUrl: nil,
            eras: [era("First Light", [song([version("Quiet Song", nil)], evolution: 0, order: [0])])],
            trackerStats: nil, notices: nil, totalSongs: nil, totalVersions: nil,
            tabs: [TabSection(kind: "fakes", name: "Fakes", entries: [
                entry("Quiet Song", 0, era: "First Light", tab: "fakes")
            ])]
        )
        let page = page(payload(tab: 0, row: 0, of: artist), in: artist)
        #expect(page.cardHeading == "Fakes")
        #expect(page.openedID == page.card?.id)
        #expect(page.rows.count == 1)
    }

    @Test func `an entry keeps its song when its row moves`() {
        let nova = nova()
        let moved = payload(tab: 1, row: 0, of: nova) { self.entry($0.name, 9, evolution: 1, links: ["s0"]) }
        let page = page(moved, in: nova)
        #expect(tags(page) == ["V1", "V2", "V3", "V4", "V5"])
        #expect(page.cardHeading == "🎹 Stems")
        #expect(ArtistViewModel(artist: nova).relatedGroups(for: moved).count == 2)
    }
}
