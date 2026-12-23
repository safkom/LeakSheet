import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct SongEvolutionTests {
    private func version(_ name: String, _ tag: String?, alts: [String]? = nil, link: String? = nil) -> SongVersion {
        SongVersion(name: name, versionTag: tag, altTitles: alts, links: link.map { ["https://pillows.su/f/\($0)"] })
    }

    private func song(_ versions: SongVersion..., evolution: Int? = nil, order: [Int]? = nil) -> Song {
        Song(
            baseName: versions[0].name, songKey: Song.nameKey(versions[0].name), versions: versions, badge: nil,
            evolution: evolution, evolutionOrder: order
        )
    }

    private func era(_ name: String, _ songs: Song...) -> Era {
        Era(
            name: name, altNames: nil, description: nil, timeline: nil, artUrl: "\(name).jpg",
            sections: [Section(name: "", group: nil, songs: songs)],
            songCount: nil, versionCount: nil
        )
    }

    private func artist(_ eras: Era...) -> Artist {
        Artist(
            name: "Nova", slug: "nova", sourceUrl: nil, eras: eras, trackerStats: nil, notices: nil,
            totalSongs: nil, totalVersions: nil, tabs: nil
        )
    }

    private func nova(withIds: Bool = true) -> Artist {
        func id(_ id: Int, _ order: [Int]) -> (Int?, [Int]?) { withIds ? (id, order) : (nil, nil) }
        let (paper, paperOrder) = id(0, [0, 2])
        let (tin, tinOrder) = id(0, [1])
        let (glass, glassOrder) = id(0, [3])
        let (other, otherOrder) = id(1, [0])
        return artist(
            era("Era A",
                song(version("Paper Lantern", "V1", alts: ["Tin Roof"]), version("Paper Lantern", "V3"),
                     evolution: paper, order: paperOrder),
                song(version("Tin Roof", "V2", alts: ["Paper Lantern"]), evolution: tin, order: tinOrder)),
            era("Era B",
                song(version("Glass Harbor", "V4", alts: ["Paper Lantern"], link: "g4"),
                     evolution: glass, order: glassOrder),
                song(version("Paper Lantern", "V1", link: "other"), evolution: other, order: otherOrder)),
            era("Era C", song(version("Loose Song", "V1", alts: ["Glass Harbor"])))
        )
    }

    private func payload(
        _ name: String, in eraName: String, of artist: Artist, change: (Song) -> Song? = { $0 }
    ) -> SongDetailPayload {
        let era = artist.eras.first { $0.name == eraName }!
        let song = era.allSongs.first { $0.baseName == name }!
        return SongDetailPayload(
            song: change(song), version: song.versions[0], artistName: artist.name, artistSlug: artist.slug,
            eraName: eraName, eraArt: era.artUrl
        )
    }

    private func labels(_ strip: VersionStrip) -> [String] {
        strip.entries.map { "\($0.eraName)/\($0.version.name) \($0.version.versionTag ?? "-")" }
    }

    private func related(_ payload: SongDetailPayload, in artist: Artist) -> [String] {
        ArtistViewModel(artist: artist).linkedRefs(for: payload).map { "\($0.eraName)/\($0.song.baseName)" }
    }

    private let whole = [
        "Era A/Paper Lantern V1", "Era A/Tin Roof V2", "Era A/Paper Lantern V3", "Era B/Glass Harbor V4"
    ]

    @Test func `the strip holds the whole evolution in order`() {
        let nova = nova()
        let viewModel = ArtistViewModel(artist: nova)
        for (name, era) in [("Glass Harbor", "Era B"), ("Tin Roof", "Era A"), ("Paper Lantern", "Era A")] {
            let strip = viewModel.versionStrip(for: payload(name, in: era, of: nova))
            #expect(labels(strip) == whole)
            #expect(strip.heading == "Evolution")
            #expect(strip.showsTitles)
        }
    }

    @Test func `a song kept apart is related, not a version`() {
        let nova = nova()
        let viewModel = ArtistViewModel(artist: nova)
        #expect(related(payload("Paper Lantern", in: "Era A", of: nova), in: nova).contains("Era B/Paper Lantern"))

        let other = payload("Paper Lantern", in: "Era B", of: nova)
        let strip = viewModel.versionStrip(for: other)
        #expect(labels(strip) == ["Era B/Paper Lantern V1"])
        #expect(strip.heading == "Versions")
        #expect(related(other, in: nova).contains("Era A/Paper Lantern"))
    }

    @Test func `related keeps links outside the evolution`() {
        let nova = nova()
        #expect(related(payload("Glass Harbor", in: "Era B", of: nova), in: nova) == [
            "Era B/Paper Lantern", "Era C/Loose Song"
        ])
    }

    @Test func `the strip uses the current tracker's ids`() {
        let nova = nova()
        let viewModel = ArtistViewModel(artist: nova)
        let stale = payload("Glass Harbor", in: "Era B", of: nova) {
            Song(baseName: $0.baseName, songKey: $0.songKey, versions: $0.versions, badge: nil, evolution: 1, evolutionOrder: [0])
        }
        #expect(labels(viewModel.versionStrip(for: stale)) == whole)
        let saved = payload("Glass Harbor", in: "Era B", of: nova) { _ in nil }
        #expect(labels(viewModel.versionStrip(for: saved)) == whole)
    }

    @Test func `two songs of one name in one era keep their own evolution`() {
        let doubled = artist(
            era("Era A",
                song(version("Paper Lantern", "V1", link: "a"), evolution: 0, order: [0]),
                song(version("Paper Lantern", "V1", link: "b"), evolution: 1, order: [0])),
            era("Era B", song(version("Paper Lantern", "V2", link: "c"), evolution: 1, order: [1]))
        )
        let second = doubled.eras[0].allSongs[1]
        let opened = SongDetailPayload(
            song: second, version: second.versions[0], artistName: "Nova", artistSlug: "nova", eraName: "Era A", eraArt: nil
        )
        let strip = ArtistViewModel(artist: doubled).versionStrip(for: opened)
        #expect(strip.entries.map(\.version.links) == [["https://pillows.su/f/b"], ["https://pillows.su/f/c"]])
    }

    @Test func `a filtered song opens with every version`() {
        let nova = nova()
        let filtered = payload("Paper Lantern", in: "Era A", of: nova) {
            $0.withFilteredVersions { $0.versionTag == "V1" }
        }
        #expect(filtered.song?.evolution == 0)
        #expect(filtered.song?.evolutionOrder == [0, 2])
        #expect(labels(ArtistViewModel(artist: nova).versionStrip(for: filtered)) == whole)
    }

    @Test func `identical rows keep separate chips`() {
        let twins = artist(era(
            "Era A",
            song(version("Paper Lantern", nil), evolution: 0, order: [0]),
            song(version("Paper Lantern", nil), evolution: 0, order: [1])
        ))
        let strip = ArtistViewModel(artist: twins).versionStrip(for: payload("Paper Lantern", in: "Era A", of: twins))
        #expect(Set(strip.entries.map(\.id)).count == 2)
    }

    @Test func `identical rows of one song keep separate chips and one selection`() throws {
        let twins = artist(
            era("Era A", song(version("Paper Lantern", nil), version("Paper Lantern", nil), order: [])),
            era("Era B", song(version("Tin Roof", "V1", alts: ["Paper Lantern"])))
        )
        let viewModel = ArtistViewModel(artist: twins)
        let opened = payload("Paper Lantern", in: "Era A", of: twins)
        let related = viewModel.relatedVersions(for: payload("Tin Roof", in: "Era B", of: twins))
        for entries in [viewModel.versionStrip(for: opened).entries, VersionStrip(ownVersionsOf: opened).entries, related] {
            #expect(entries.count == 2)
            #expect(Set(entries.map(\.id)).count == 2)
            let versionID = opened.version.id
            #expect(entries.selected(id: nil, versionID: versionID, eraName: "Era A")?.id == entries.first?.id)
            #expect(entries.selected(id: entries.last?.id, versionID: versionID, eraName: "Era A")?.id == entries.last?.id)
            #expect(entries.selected(id: nil, versionID: versionID, eraName: "Era B") == nil)
        }
    }

    @Test func `a renamed era does not mix songs kept apart`() {
        let nova = nova()
        let viewModel = ArtistViewModel(artist: nova)
        func saved(_ version: SongVersion) -> SongDetailPayload {
            SongDetailPayload(
                song: nil, version: version, artistName: "Nova", artistSlug: "nova", eraName: "Era B (2020)", eraArt: nil
            )
        }
        let other = saved(version("Paper Lantern", "V1", link: "other"))
        #expect(labels(viewModel.versionStrip(for: other)) == ["Era B/Paper Lantern V1"])
        #expect(related(other, in: nova).contains("Era A/Paper Lantern"))
        #expect(labels(viewModel.versionStrip(for: saved(version("Paper Lantern", "V9")))) == whole)
    }

    @Test func `links of a song kept apart stay reachable`() {
        let nova = artist(
            era("Era A", song(version("Paper Lantern", "V1", alts: ["Tin Roof"]), evolution: 0, order: [0])),
            era("Era B", song(version("Paper Lantern", "V1", link: "other"), evolution: 1, order: [0])),
            era("Era C", song(version("Tin Roof", nil)))
        )
        #expect(related(payload("Paper Lantern", in: "Era B", of: nova), in: nova) == [
            "Era A/Paper Lantern", "Era C/Tin Roof"
        ])
    }

    @Test(arguments: [nil, [0], [0, 1, 2]] as [[Int]?])
    func `a wrong order list falls back to sheet order`(order: [Int]?) {
        let broken = artist(
            era("Era A", song(version("Paper Lantern", "V2"), version("Paper Lantern", "V3"), evolution: 0, order: order)),
            era("Era B", song(version("Paper Lantern", "V1"), evolution: 0, order: [0]))
        )
        let strip = ArtistViewModel(artist: broken).versionStrip(for: payload("Paper Lantern", in: "Era A", of: broken))
        #expect(labels(strip) == ["Era A/Paper Lantern V2", "Era A/Paper Lantern V3", "Era B/Paper Lantern V1"])
    }

    @Test func `without evolution ids the strips are the ones of one title`() {
        let old = nova(withIds: false)
        let opened = payload("Paper Lantern", in: "Era A", of: old)
        let strip = ArtistViewModel(artist: old).versionStrip(for: opened)
        #expect(labels(strip) == ["Era A/Paper Lantern V1", "Era A/Paper Lantern V3", "Era B/Paper Lantern V1"])
        #expect(strip.heading == "Versions")
        #expect(related(opened, in: old) == ["Era A/Tin Roof", "Era B/Glass Harbor"])
    }

    @Test func `one title shows tags only`() {
        let plain = artist(
            era("Era A", song(version("Paper Lantern", "V1"), evolution: 0, order: [0])),
            era("Era B", song(version("Paper Lantern", "V2"), evolution: 0, order: [1]))
        )
        let strip = ArtistViewModel(artist: plain).versionStrip(for: payload("Paper Lantern", in: "Era A", of: plain))
        #expect(!strip.showsTitles)
        #expect(strip.heading == "Evolution")
    }

    @Test func `a chip names the title or the tag`() {
        let tagged = ArtistViewModel.CrossEraVersion(
            version: version("Paper Lantern [V2]", "V2"), song: nil, eraName: "Era A", eraArt: nil
        )
        #expect(tagged.label(showsTitle: true) == .init(title: "Paper Lantern", detail: "V2 · Era A"))
        #expect(tagged.label(showsTitle: false) == .init(title: "V2", detail: "Era A"))
        let untagged = ArtistViewModel.CrossEraVersion(
            version: version("Paper Lantern", nil), song: nil, eraName: "Era A", eraArt: nil
        )
        #expect(untagged.label(showsTitle: true) == .init(title: "Paper Lantern", detail: "Era A"))
        #expect(untagged.label(showsTitle: false) == .init(title: "Paper Lantern", detail: "Era A"))
    }

    @Test func `playback stays with the chosen version's song and era`() throws {
        let nova = nova()
        let strip = ArtistViewModel(artist: nova).versionStrip(for: payload("Tin Roof", in: "Era A", of: nova))
        let glass = try #require(strip.entries.last)
        let playback = strip.playback(from: glass, artistName: "Nova", artistSlug: "nova")
        #expect(playback.items == [PlaybackListItem(
            version: glass.version, artistName: "Nova", eraName: "Era B", artUrl: "Era B.jpg", artistSlug: "nova"
        )])
        #expect(playback.start == 0)
    }

    @Test func `a payload outside its tracker shows its own versions`() {
        let nova = nova()
        let strip = VersionStrip(ownVersionsOf: payload("Paper Lantern", in: "Era A", of: nova))
        #expect(labels(strip) == ["Era A/Paper Lantern V1", "Era A/Paper Lantern V3"])
        #expect(strip.heading == "Versions")
    }
}
