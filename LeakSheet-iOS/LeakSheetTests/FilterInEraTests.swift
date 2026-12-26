import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct FilterInEraTests: SectionSearchFixture {
    private func model(
        _ artist: Artist? = nil, on filter: SongFilter = .all, staysInEra: Bool = true
    ) async -> ArtistViewModel {
        await ArtistViewModel.make(
            artist: artist ?? starredTracker, openingOn: filter, filtersStayInEra: staysInEra
        )
    }

    private func settle(_ model: ArtistViewModel) async { await model.filterTask?.value }

    private func songNames(_ model: ArtistViewModel) -> [String] {
        model.eraRows.compactMap { if case .song(let song, _, _, _, _, _, _) = $0 { song.baseName } else { nil } }
    }

    @Test(arguments: EraOpeningTests.Flag.allCases)
    func `a badge filter keeps the open era, on and off`(flag: EraOpeningTests.Flag) async {
        let model = await model()
        model.openEra("Era A")
        flag.toggle(model)
        await settle(model)
        #expect(model.expandedEra == "Era A")
        #expect(model.content.state.hasBadgeFilter)
        flag.toggle(model)
        await settle(model)
        #expect(model.expandedEra == "Era A")
        #expect(songNames(model) == ["Bright A", "Plain A"])
    }

    @Test func `Recent lists the open era and leaving the era keeps the filter`() async {
        let model = await model()
        model.openEra("Era B")
        model.toggleRecents()
        await settle(model)
        #expect(model.content.state.era == "Era B")
        #expect(model.visibleRecents.map(\.version.name) == ["Plain B", "Bright B"])

        model.openEra(nil)
        await settle(model)
        #expect(model.recents)
        #expect(model.visibleRecents.count == 5)
    }

    @Test func `turning Recent off leaves the era open`() async {
        let model = await model()
        model.openEra("Era B")
        model.toggleRecents()
        await settle(model)
        model.toggleRecents()
        await settle(model)
        #expect(model.expandedEra == "Era B")
        #expect(songNames(model) == ["Bright B", "Plain B"])
    }

    @Test func `one matching era does not open by itself`() async {
        let model = await model(artist)
        model.toggleBestOf()
        await settle(model)
        #expect(model.content.eras.map(\.era.name) == ["Era A"])
        #expect(model.expandedEra == nil)
    }

    @Test func `an era opened while a filter runs shows its songs at once`() async {
        let model = await model()
        model.toggleBestOf()
        model.openEra("Era A")
        #expect(songNames(model) == ["Bright A", "Plain A"], "an empty era would say that it has no songs")
        await settle(model)
        #expect(songNames(model) == ["Bright A"])
    }

    @Test func `Recent starts with the newest and only turns round`() async {
        let model = await model(on: .recent)
        #expect(model.content.state.sort == .newest)
        #expect(model.visibleRecents.first?.version.name == "Plain C")
        model.sort(by: .leaked)
        await settle(model)
        #expect(model.visibleRecents.first?.version.name == "Bright A")
        model.sort(by: .leaked)
        await settle(model)
        #expect(model.content.state.sort == .newest)
    }

    @Test func `another list starts in the tracker order`() async {
        let model = await model(sectioned([videos, misc]))
        let changes: [(String, (ArtistViewModel) -> Void)] = [
            ("no era", { $0.openEra(nil) }),
            ("Recent", { $0.toggleRecents() }),
            ("a section", { $0.selectTab($0.availableTabs[0].id) }),
            ("a search", { $0.debouncedQuery = "paper"; $0.applyFilters() })
        ]
        for (name, change) in changes {
            model.openEra("Era A")
            model.sort(by: .title)
            await settle(model)
            #expect(model.content.state.sort == SongSort(key: .title))
            change(model)
            await settle(model)
            #expect(model.songSort == nil, "\(name)")
            model.debouncedQuery = ""
            if model.recents { model.toggleRecents() }
            model.selectTab(nil)
            await settle(model)
        }
    }

    @Test func `clearing a search returns to the open era in the tracker order`() async {
        let model = await model()
        model.openEra("Era A")
        model.debouncedQuery = "plain"
        model.applyFilters()
        await settle(model)
        model.sort(by: .title)
        await settle(model)
        #expect(model.content.searchResults.map(\.song.baseName) == ["Plain A", "Plain B", "Plain C"])
        #expect(model.content.state.era == nil)
        model.debouncedQuery = ""
        model.applyFilters()
        await settle(model)
        #expect(model.expandedEra == "Era A")
        #expect(model.content.state == FilterState())
    }

    @Test func `a search under Recent still lists the best match first`() async {
        let model = await model(on: .recent)
        model.debouncedQuery = "plain a"
        model.applyFilters()
        await settle(model)
        #expect(model.content.state.sort == nil)
    }

    @Test func `the last of two quick clicks wins`() async {
        let model = await model()
        model.openEra("Era A")
        model.sort(by: .title)
        model.sort(by: .title)
        await settle(model)
        #expect(model.content.state.sort == SongSort(key: .title, isReversed: true))
        #expect(songNames(model) == ["Plain A", "Bright A"])
    }

    @Test func `a sort leaves the playing song and its Up Next alone until the next click`() async throws {
        let model = await model(tracker([
            era("Era A", songs: ["Moss", "Zinc", "Amber"].map { song($0, versions: [version($0)]) }),
            era("Era B", songs: [song("Tide", versions: [version("Tide")])])
        ]))
        model.openEra("Era A")
        func context() throws -> EraSongContext {
            try #require(model.eraPlaybackContexts.first { $0.eraName == "Era A" })
        }
        var queue = PlaybackQueueLogic()
        queue.setArtistEras(model.eraPlaybackContexts)
        let unsorted = try context()
        _ = queue.playInEra(unsorted.versions[0], context: unsorted)
        #expect(queue.upcoming(limit: 9).map(\.version.name) == ["Zinc", "Amber"])

        model.sort(by: .title)
        await settle(model)
        queue.setArtistEras(model.eraPlaybackContexts)
        #expect(queue.upcoming(limit: 9).map(\.version.name) == ["Zinc", "Amber"])

        let sorted = try context()
        #expect(sorted.versions == model.filteredEra(named: "Era A")?.streamableVersions)
        _ = queue.playInEra(sorted.versions[0], context: sorted)
        #expect(queue.upcoming(limit: 9).map(\.version.name) == ["Moss", "Zinc"])
        _ = queue.next()
        _ = queue.next()
        guard case .play(let following) = queue.next() else {
            Issue.record("the next era must follow the last song")
            return
        }
        #expect(following.version.name == "Tide")
    }

    @Test func `sorting keeps open songs open and a filter closes them`() async {
        let model = await model(artist)
        model.openEra("Era A")
        model.toggleSongExpansion(eraName: "Era A", ordinal: 0)
        model.sort(by: .title)
        await settle(model)
        #expect(songNames(model) == ["Plain Song", "Starred Song"])
        #expect(model.isSongExpanded(eraName: "Era A", ordinal: 0))
        model.toggleNoSnippets()
        await settle(model)
        #expect(model.expandedSongs.isEmpty)
    }

    @Test func `a refresh keeps the era, the filter, the sort and open songs`() async {
        let old = await model(artist)
        old.openEra("Era A")
        old.toggleNoSnippets()
        old.sort(by: .title)
        await settle(old)
        old.toggleSongExpansion(eraName: "Era A", ordinal: 0)

        let fresh = await model(artist)
        await fresh.adoptUserState(from: old)
        #expect(fresh.content.state == old.content.state)
        #expect(fresh.expandedEra == "Era A")
        #expect(fresh.songSort == SongSort(key: .title))
        #expect(fresh.expandedSongs == ["Era A::0"])
        #expect(songNames(fresh) == songNames(old))
    }

    @Test func `a refresh keeps Recent inside the open era`() async {
        let old = await model()
        old.openEra("Era B")
        old.toggleRecents()
        await settle(old)
        let fresh = await model()
        await fresh.adoptUserState(from: old)
        #expect(fresh.content.state.era == "Era B")
        #expect(fresh.visibleRecents.map(\.version.name) == ["Plain B", "Bright B"])
    }

    @Test func `the iPhone keeps its filters across all eras and its own Recent order`() async {
        let model = await model(on: .recent, staysInEra: false)
        #expect(model.content.state == FilterState(recents: true))
        model.toggleRecents()
        model.toggleEra("Era A")
        model.toggleBestOf()
        #expect(model.expandedEra == nil)
    }
}
