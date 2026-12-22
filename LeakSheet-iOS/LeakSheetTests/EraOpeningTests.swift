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
}
