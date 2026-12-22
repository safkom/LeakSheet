import Foundation
import Testing

@testable import LeakSheet

struct SongFilterTests: FilterPipelineFixture {
    private func freshDefaults() -> UserDefaults {
        let name = "SongFilterTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defaults.removePersistentDomain(forName: name)
        return defaults
    }

    @Test(arguments: [
        (SongFilter.all, false, false), (.bestOf, true, false),
        (.recent, false, true), (.recentBest, true, true)
    ]) @MainActor
    func `each chip sets its flags and reads back`(filter: SongFilter, bestOf: Bool, recents: Bool) {
        let vm = ArtistViewModel(artist: starredTracker)
        vm.toggleGrails()
        vm.noSnippets = true
        vm.show(filter)
        #expect(vm.bestOf == bestOf)
        #expect(vm.recents == recents)
        #expect(!vm.grails && !vm.worstOf)
        #expect(vm.noSnippets)
        #expect(vm.songFilter == filter)
    }

    @Test @MainActor func `Worst Of and Grails deselect the chips`() {
        let vm = ArtistViewModel(artist: starredTracker)
        for toggle in [vm.toggleOnlyWorstOf, vm.toggleOnlyGrails] {
            vm.show(.recentBest)
            toggle()
            #expect(vm.songFilter == nil)
            #expect(!vm.recents)
            toggle()
            #expect(vm.songFilter == .all)
        }
    }

    @Test @MainActor func `the chip that is already on keeps the open era`() {
        let vm = ArtistViewModel(artist: starredTracker)
        vm.toggleEra("Era A")
        vm.show(.all)
        #expect(vm.expandedEra == "Era A")
    }

    @Test @MainActor func `a tracker opens on the asked filter`() async {
        let vm = await ArtistViewModel.make(artist: starredTracker, openingOn: .recentBest)
        #expect(vm.songFilter == .recentBest)
        #expect(vm.content.recentResults.count == 2)
        #expect(!vm.isFiltering)
    }

    @Test(arguments: [SongFilter.bestOf, .recent, .recentBest]) @MainActor
    func `a filter with nothing to show opens on All`(filter: SongFilter) async {
        let plain = tracker([era("Era A", songs: [song("Plain", versions: [version("Plain")])])])
        let vm = await ArtistViewModel.make(artist: plain, openingOn: filter)
        #expect(vm.songFilter == .all)
        #expect(vm.content.eras.count == 1)
    }

    @Test func `the stored filter survives, and an unknown value means All`() {
        let defaults = freshDefaults()
        #expect(SongFilter.remembered(in: defaults) == .all)
        SongFilter.recentBest.remember(in: defaults)
        #expect(SongFilter.remembered(in: defaults) == .recentBest)
        defaults.set("retired", forKey: SongFilter.storageKey)
        #expect(SongFilter.remembered(in: defaults) == .all)
    }

    @Test(arguments: [SongFilter.bestOf, .recentBest]) @MainActor
    func `search looks past the chips it hides, and gives them back`(filter: SongFilter) async {
        let vm = await ArtistViewModel.make(artist: starredTracker, openingOn: filter)
        vm.debouncedQuery = "plain a"
        vm.applyFilters()
        await vm.filterTask?.value
        #expect(vm.content.searchResults.map(\.version.name) == ["Plain A"])
        vm.debouncedQuery = ""
        vm.applyFilters()
        await vm.filterTask?.value
        #expect(vm.songFilter == filter)
        #expect(vm.shownCount == 2)
    }
}
