import Foundation
import Testing

@testable import LeakSheet

struct SortedContentTests: SectionSearchFixture {
    private static let era = "Paper Lanterns"

    private func link(_ name: String) -> String { "https://pillows.su/f/\(name.filter(\.isLetter))" }

    private func one(_ name: String, badge: String? = nil, leaked: String? = nil, filed: String? = nil) -> Song {
        song(name, versions: [
            version(name, badge: badge, leakDate: leaked, fileDate: filed, link: link(name))
        ])
    }

    private var lanterns: Artist {
        let zinc = song("Zinc", versions: [
            version("Zinc", tag: "V1", badge: "best", quality: "Low Quality", leakDate: "2024", link: link("Za")),
            version("Zinc", tag: "V2", badge: "best", leakDate: "2024", link: link("Zb"))
        ])
        return tracker([
            Era(
                name: Self.era, altNames: nil, description: nil, timeline: nil, artUrl: nil,
                sections: [
                    Section(name: "Demos", group: "Early", songs: [zinc, one("Amber", leaked: "N/A", filed: "2027")]),
                    Section(name: "Album", group: "Late", songs: [one("Moss", badge: "best", leaked: "Feb 1, 2024")])
                ],
                songCount: nil, versionCount: nil
            ),
            era("Second Light", songs: [
                one("Tide", leaked: "Apr 1, 2024"), one("Birch", badge: "best", leaked: "2023")
            ])
        ])
    }

    private func content(_ state: FilterState, of artist: Artist? = nil) -> FilteredContent {
        ArtistViewModel.computeContent(artist: artist ?? lanterns, state: state, eraStats: [:])
    }

    private let byTitle = SongSort(key: .title)

    @Test @MainActor func `a sorted era keeps its song positions and drops its headings`() {
        let vm = ArtistViewModel(artist: lanterns)
        vm.content = content(FilterState(era: Self.era, sort: byTitle))
        vm.expandedEra = Self.era
        vm.expandedSongs = ["\(Self.era)::0"]
        vm.rebuildEraRows()

        let rows = vm.eraRows.filter { $0.eraName == Self.era }
        #expect(!rows.contains {
            switch $0 {
            case .groupHeader, .sectionHeader: true
            default: false
            }
        })
        let shown = rows.compactMap { row -> String? in
            switch row {
            case .song(let song, _, _, _, _, _, let ordinal): "\(song.baseName) \(ordinal)"
            case .version(let version, _, _, _, _, _, _): version.versionTag
            default: nil
            }
        }
        #expect(shown == ["Amber 1", "Moss 2", "Zinc 0", "V1", "V2"])
    }

    @Test func `a sorted era plays in its sorted order`() {
        let eras = content(FilterState(era: Self.era, sort: byTitle)).eras
        #expect(eras.first?.streamableVersions.map(\.name) == ["Amber", "Moss", "Zinc", "Zinc"])
        #expect(eras.first?.streamableVersions.compactMap(\.versionTag) == ["V1", "V2"])
        #expect(eras.first?.allSongs.map(\.baseName) == ["Zinc", "Amber", "Moss"])
        #expect(eras.last?.order == nil)
    }

    @Test func `Best Of across eras sorts as one list of the versions that play`() {
        let sorted = content(FilterState(bestOf: true, sort: byTitle)).sortedSongs
        #expect(sorted.map(\.song.baseName) == ["Birch", "Moss", "Zinc"])
        #expect(sorted.map(\.era.name) == ["Second Light", Self.era, Self.era])
        #expect(sorted.last?.version.versionTag == "V2")
        #expect(content(FilterState(bestOf: true)).sortedSongs.isEmpty)
    }

    @Test func `Recent sorts the whole list and its playback`() throws {
        let songs = (1...150).map { one("Song \(151 - $0)", leaked: "Jan 15, 2024") }
        let recent = content(FilterState(recents: true, sort: byTitle), of: tracker([era("Era A", songs: songs)]))
        #expect(recent.recentResults.map(\.version.name) == (1...150).map { "Song \($0)" })
        #expect(recent.recentPlaybackItems.map(\.version.name) == (1...150).map { "Song \($0)" })
        let tenth = recent.recentResults[9]
        #expect(recent.recentStreamIndex[tenth.id] == 9)
    }

    @Test func `Recent in an era lists only that era`() {
        let recent = content(FilterState(recents: true, era: "Second Light"))
        #expect(recent.recentResults.map(\.version.name) == ["Tide", "Birch"])
        #expect(recent.recentPlaybackItems.count == 2)
    }

    @Test func `a leak date that says nothing does not hide the file date`() {
        let recent = content(FilterState(recents: true, sort: .newest))
        #expect(recent.recentResults.first?.version.name == "Amber")
    }

    @Test func `found songs sort when they are the page, not in groups`() {
        let songs = ["Paper Kite", "Paper Boat"].map { one($0, leaked: "2024") }
        let onlySongs = tracker([era("Era A", songs: songs)])
        let found = content(FilterState(query: "paper", sort: byTitle), of: onlySongs)
        #expect(found.page == .songResults)
        #expect(found.searchResults.map(\.song.baseName) == ["Paper Boat", "Paper Kite"])

        let sections = sectioned([videos, misc])
        let grouped = content(FilterState(query: "paper", sort: byTitle), of: sections)
        #expect(grouped.page == .groups)
        #expect(grouped.searchGroups == content(FilterState(query: "paper"), of: sections).searchGroups)
    }

    @Test func `the state without its order compares equal`() {
        var state = FilterState(bestOf: true, era: Self.era, sort: byTitle)
        #expect(state.hasBadgeFilter)
        #expect(state.unsorted == FilterState(bestOf: true))
        state.bestOf = false
        #expect(!state.hasBadgeFilter)
    }
}
