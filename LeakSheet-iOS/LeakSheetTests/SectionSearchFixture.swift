import Foundation

@testable import LeakSheet

protocol SectionSearchFixture: FilterPipelineFixture {}

extension SectionSearchFixture {
    func entry(
        _ name: String, tab: String, row: Int, era: String = "Era A", notes: String? = nil,
        date: String? = nil, available: String? = "Full"
    ) -> MiscEntry {
        MiscEntry(
            eraName: era, rowIndex: row, name: name, notes: notes, entryType: nil, date: date,
            length: nil, available: available, quality: nil, streaming: nil,
            links: ["https://pillows.su/f/\(tab)\(row)"], sourceTab: tab
        )
    }

    func tab(_ kind: String, _ name: String, _ entries: [MiscEntry]) -> TabSection {
        TabSection(kind: kind, name: name, entries: entries)
    }

    var stems: TabSection {
        tab("stems", "🌱 Stems", [
            entry("Paper Lantern", tab: "Stems", row: 0),
            entry("Paper Lantern", tab: "Stems", row: 1),
            entry("Paper Lantern", tab: "Stems", row: 2, available: "Snippet"),
            entry("Paper Lantern", tab: "Stems", row: 3)
        ])
    }

    var videos: TabSection {
        tab("music_videos", "🎥 Music Videos", [
            entry("Paper Lantern (Live)", tab: "Music Videos", row: 0),
            entry("Café Señor", tab: "Music Videos", row: 1)
        ])
    }

    var fakes: TabSection {
        tab("fakes", "Fakes", [entry("Paper Lantern", tab: "Fakes", row: 0)])
    }

    var misc: TabSection {
        tab("misc", "Misc", [
            entry("Studio Clip", tab: "Misc", row: 0, notes: "Paper Lantern in the background", date: "01/01/2020"),
            entry("Paper Lantern Demo", tab: "Misc", row: 1, date: "01/01/2024")
        ])
    }

    func sectioned(_ tabs: [TabSection]?) -> Artist {
        let lantern = song("Paper Lantern", versions: (1...10).map {
            version("Paper Lantern", tag: "V\($0)", leakDate: "01/10/2024", link: "https://pillows.su/f/v\($0)")
        })
        return Artist(
            name: "Nova Vale", slug: "nova-vale", sourceUrl: nil,
            eras: [era("Era A", songs: [
                lantern,
                song("Tin Roof", versions: [version("Tin Roof", leakDate: "01/11/2024")]),
                song("???", versions: [version("???", leakDate: "01/12/2024")])
            ])],
            trackerStats: nil, notices: nil, totalSongs: nil, totalVersions: nil, tabs: tabs
        )
    }

    var sections: Artist {
        sectioned([
            stems, videos, fakes, misc,
            tab("best_of", "Best Of", [entry("Paper Lantern", tab: "Best Of", row: 0)])
        ])
    }

    func find(
        _ query: String, in artist: Artist? = nil, _ configure: (inout FilterState) -> Void = { _ in }
    ) -> FilteredContent {
        var state = FilterState(query: query.lowercased())
        configure(&state)
        return ArtistViewModel.computeContent(artist: artist ?? sections, state: state, eraStats: [:])
    }
}
