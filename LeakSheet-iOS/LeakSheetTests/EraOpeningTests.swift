import Foundation
import Testing

@testable import LeakSheet

struct EraOpeningTests: FilterPipelineFixture {
    enum Flag: CaseIterable {
        case best, worst, grails

        var badge: String {
            switch self {
            case .best: "best"
            case .worst: "worst"
            case .grails: "grail"
            }
        }

        @MainActor func toggle(_ vm: ArtistViewModel) {
            switch self {
            case .best: vm.toggleBestOf()
            case .worst: vm.toggleWorstOf()
            case .grails: vm.toggleGrails()
            }
        }
    }

    private func trackerWithTwoErasMatching(_ flag: Flag) -> Artist {
        tracker(["Era A", "Era B"].map { name in
            era(name, songs: [song("Song", versions: [version("Song", badge: flag.badge)])])
        })
    }

    @MainActor private func openEras(_ vm: ArtistViewModel) -> [String] {
        vm.eraRows.compactMap { row in
            if case .card(let filtered, true) = row { return filtered.era.name }
            return nil
        }
    }

    @Test(arguments: Flag.allCases) @MainActor
    func `eras start closed under a badge filter and open one at a time`(flag: Flag) async {
        let vm = ArtistViewModel(artist: trackerWithTwoErasMatching(flag))
        vm.toggleEra("Era A")
        flag.toggle(vm)
        await vm.filterTask?.value
        #expect(openEras(vm) == [])
        vm.toggleEra("Era A")
        #expect(openEras(vm) == ["Era A"])
        vm.toggleEra("Era B")
        #expect(openEras(vm) == ["Era B"])
    }

    @Test @MainActor func `the only matching era starts open`() async {
        let vm = ArtistViewModel(artist: artist)
        vm.toggleBestOf()
        await vm.filterTask?.value
        #expect(openEras(vm) == ["Era A"])
    }

    @Test @MainActor func `the only matching era can be closed`() async {
        let vm = ArtistViewModel(artist: artist)
        vm.toggleBestOf()
        await vm.filterTask?.value
        vm.toggleEra("Era A")
        #expect(openEras(vm) == [])
    }

    @Test @MainActor func `Best Of on and off before the list lands leaves rows and open era in step`() async {
        let vm = ArtistViewModel(artist: starredTracker)
        vm.toggleEra("Era A")
        vm.toggleBestOf()
        vm.toggleBestOf()
        await vm.filterTask?.value
        #expect(vm.expandedEra == nil)
        #expect(openEras(vm) == [])
    }

    @Test @MainActor func `a refresh under Best Of keeps the open era`() async {
        let old = ArtistViewModel(artist: starredTracker)
        old.toggleBestOf()
        await old.filterTask?.value
        old.toggleEra("Era B")
        let fresh = ArtistViewModel(artist: starredTracker)
        await fresh.adoptUserState(from: old)
        #expect(fresh.bestOf)
        #expect(openEras(fresh) == ["Era B"])
    }

    @Test(arguments: [
        (SongFilter.recent, SongFilter.all), (.recentBest, .bestOf), (.bestOf, .bestOf), (.all, .all)
    ]) @MainActor
    func `a jump leaves the date order and opens the era`(from: SongFilter, to: SongFilter) async {
        let vm = await ArtistViewModel.make(artist: starredTracker, openingOn: from)
        await vm.jumpToEra("Era B")
        #expect(vm.songFilter == to)
        #expect(openEras(vm) == ["Era B"])
    }

    @Test @MainActor func `the grid lists matching eras in tracker order`() async {
        let vm = await ArtistViewModel.make(artist: starredTracker, openingOn: .recentBest)
        #expect(await vm.eraChoices().map(\.era.name) == ["Era A", "Era B"])
        vm.show(.recent)
        #expect(await vm.eraChoices().map(\.era.name) == ["Era A", "Era B", "Era C"])
    }

    @Test @MainActor func `a jump from Recent keeps snippets hidden and the promised count`() async throws {
        let vm = await ArtistViewModel.make(artist: starredTracker, openingOn: .recent)
        vm.toggleNoSnippets()
        await vm.filterTask?.value
        let promised = try #require(await vm.eraChoices().first { $0.era.name == "Era B" }).allSongs.count
        await vm.jumpToEra("Era B")
        #expect(vm.noSnippets)
        #expect(vm.filteredEra(named: "Era B")?.allSongs.count == promised)
        #expect(promised == 1)
    }
}
