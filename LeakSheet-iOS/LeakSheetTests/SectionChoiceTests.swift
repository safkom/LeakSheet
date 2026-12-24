import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct SectionChoiceTests: SectionSearchFixture {
    private func model(_ artist: Artist? = nil) -> ArtistViewModel {
        ArtistViewModel(artist: artist ?? sections)
    }

    private func settle(_ vm: ArtistViewModel) async {
        await vm.debounceTask?.value
        await vm.filterTask?.value
    }

    private func searching(_ query: String, in artist: Artist? = nil) async -> ArtistViewModel {
        let vm = model(artist)
        vm.searchQuery = query
        await settle(vm)
        return vm
    }

    // MARK: - The menu

    @Test func `the menu lists sections with counts, stems last on iPhone`() {
        let items = model().sections
        #expect(items.map(\.name) == ["Unreleased", "Music Videos", "Fakes", "Misc", "Stems"])
        #expect(items.map(\.countLabel) == ["12 tracks", "2 entries", "1 entry", "2 entries", "4 entries"])
    }

    @Test func `a tracker without other tabs has no sections`() {
        #expect(model(sectioned(nil)).sections.isEmpty)
        #expect(model(sectioned([tab("best_of", "Best Of", [])])).sections.isEmpty)
    }

    @Test func `choosing a section opens it, and choosing it again keeps it open`() async {
        let vm = model()
        #expect(vm.currentSection == .unreleased)
        vm.choose(.tab(misc.id))
        vm.choose(.tab(misc.id))
        await settle(vm)
        #expect(vm.currentSection == .tab(misc.id))
        #expect(vm.content.page == .entries(tabKey: misc.id))
        vm.choose(.unreleased)
        await settle(vm)
        #expect(vm.content.page == .eras)
    }

    // MARK: - During a search

    @Test func `the numbers belong to the section on screen`() async {
        let vm = model()
        vm.choose(.tab(stems.id))
        await settle(vm)
        #expect(vm.visibleStats.total == stems.entries.count)
        #expect(vm.isShowingTabEntries)
        vm.searchQuery = "paper lantern"
        await settle(vm)
        #expect(vm.visibleStats.total == vm.artistStats.total)
        #expect(!vm.isShowingTabEntries)
        vm.choose(.tab(misc.id))
        await settle(vm)
        #expect(vm.visibleStats.total == misc.entries.count)
        #expect(vm.isShowingTabEntries)
    }

    @Test func `a list counts as a search only once its results are on screen`() async {
        let vm = model()
        vm.choose(.tab(stems.id))
        await settle(vm)
        vm.debouncedQuery = "paper lantern"
        vm.applyFilters()
        #expect(!vm.showsSearch)
        await settle(vm)
        #expect(vm.showsSearch)
    }

    @Test func `an empty narrowed search blames the search, not a filter alone`() async {
        let vm = await searching("no such name")
        vm.choose(.tab(stems.id))
        await settle(vm)
        #expect(vm.emptyTabMessage == "Nothing on this page matches your search.")
        vm.toggleNoSnippets()
        await settle(vm)
        #expect(vm.emptyTabMessage == "Nothing on this page matches your search and filters.")
        vm.searchQuery = ""
        vm.toggleNoSnippets()
        await settle(vm)
        #expect(vm.emptyTabMessage == "This page has no entries.")
    }

    @Test func `a search offers every filter, and an active one stays in reach`() async {
        let vm = model()
        vm.choose(.tab(misc.id))
        await settle(vm)
        #expect(!vm.offersBadgeFilters)
        vm.searchQuery = "paper"
        await settle(vm)
        #expect(vm.offersBadgeFilters)
        vm.toggleOnlyGrails()
        vm.searchQuery = ""
        await settle(vm)
        #expect(vm.offersBadgeFilters)
        vm.toggleOnlyGrails()
        await settle(vm)
        #expect(!vm.offersBadgeFilters)
    }

    @Test func `choosing a section during a search narrows it`() async {
        let vm = await searching("paper lantern")
        #expect(vm.currentSection == nil)
        vm.choose(.tab(stems.id))
        await settle(vm)
        #expect(vm.currentSection == .tab(stems.id))
        #expect(vm.content.page == .entries(tabKey: stems.id))
        #expect(vm.selectedTabKey == nil)
    }

    @Test func `a section chosen before the search has run still counts`() async {
        let vm = model()
        vm.searchQuery = "paper lantern"
        vm.choose(.tab(stems.id))
        await settle(vm)
        #expect(vm.content.page == .entries(tabKey: stems.id))
        #expect(vm.content.miscResults.count == 4)
    }

    @Test func `editing a narrowed search keeps the section, even with no match`() async {
        let vm = await searching("paper lantern")
        vm.choose(.tab(stems.id))
        vm.searchQuery = "tin roof"
        await settle(vm)
        #expect(vm.content.page == .entries(tabKey: stems.id))
        #expect(vm.content.miscResults.isEmpty)
        #expect(vm.narrowed == .tab(stems.id))
    }

    @Test func `all results brings the groups back`() async {
        let vm = await searching("paper lantern")
        vm.choose(.unreleased)
        await settle(vm)
        #expect(vm.content.page == .songResults)
        vm.showAllResults()
        await settle(vm)
        #expect(vm.content.page == .groups)
    }

    @Test func `clearing the search returns to the section that was open`() async {
        let vm = model()
        vm.choose(.tab(misc.id))
        vm.searchQuery = "paper lantern"
        await settle(vm)
        vm.choose(.tab(stems.id))
        await settle(vm)
        vm.searchQuery = ""
        await settle(vm)
        #expect(vm.content.page == .entries(tabKey: misc.id))
        #expect(vm.currentSection == .tab(misc.id))
        vm.searchQuery = "paper lantern"
        await settle(vm)
        #expect(vm.content.page == .groups)
    }

    @Test func `recent does not sort search results and comes back`() async {
        let vm = await ArtistViewModel.make(artist: sections, openingOn: .recent)
        vm.searchQuery = "paper lantern"
        await settle(vm)
        vm.choose(.tab(misc.id))
        await settle(vm)
        #expect(vm.content.miscResults.map(\.name) == ["Studio Clip", "Paper Lantern Demo"])
        vm.searchQuery = ""
        await settle(vm)
        #expect(vm.songFilter == .recent)
        #expect(vm.content.page == .recents)
    }

    // MARK: - Refresh

    @Test func `a refresh keeps the narrowed section, or drops it when gone`() async {
        let old = await searching("paper lantern")
        old.choose(.tab(stems.id))
        await settle(old)

        let same = model()
        await same.adoptUserState(from: old)
        await settle(same)
        #expect(same.content.page == .entries(tabKey: stems.id))

        let without = model(sectioned([videos, fakes, misc]))
        await without.adoptUserState(from: old)
        await settle(without)
        #expect(without.narrowed == nil)
        #expect(without.content.page == .groups)
    }

    // MARK: - Subtitle

    @Test(arguments: [(499, "499 tracks"), (500, "500+ tracks")])
    func `a search cut at the limit says there is more`(count: Int, label: String) async {
        let vm = model()
        vm.searchQuery = "paper lantern"
        await settle(vm)
        let one = vm.content.searchResults[0]
        vm.content = FilteredContent(state: FilterState(query: "x", narrowed: .unreleased),
                                     searchResults: Array(repeating: one, count: count))
        #expect(vm.shownCountLabel == label)
    }

    @Test func `the subtitle says what is shown`() async {
        let vm = model()
        #expect(vm.shownCountLabel == "12 tracks")
        vm.choose(.tab(misc.id))
        await settle(vm)
        #expect(vm.shownCountLabel == "Misc · 2 entries")
        vm.searchQuery = "paper lantern"
        await settle(vm)
        #expect(vm.shownCountLabel == "18 results")
        vm.choose(.tab(stems.id))
        await settle(vm)
        #expect(vm.shownCountLabel == "Stems · 4 entries")
        vm.showAllResults()
        vm.searchQuery = "tin roof"
        await settle(vm)
        #expect(vm.shownCountLabel == "1 track")
    }
}
