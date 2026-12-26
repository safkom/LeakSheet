import Foundation
import Testing

@testable import LeakSheet

@MainActor
struct RecentPagingTests: FilterPipelineFixture {
    private func recents(_ count: Int) async -> ArtistViewModel {
        let songs = (1...count).map { index in
            song("Song \(index)", versions: [version("Song \(index)", leakDate: "01/15/2024")])
        }
        return await ArtistViewModel.make(artist: tracker([era("Era A", songs: songs)]), openingOn: .recent)
    }

    @Test func `a row near the end loads the next page, once`() async {
        let vm = await recents(150)
        #expect(vm.visibleRecents.count == 60)
        vm.recentAppeared(at: 51)
        #expect(vm.visibleRecents.count == 60)
        vm.recentAppeared(at: 52)
        #expect(vm.visibleRecents.count == 120)
        vm.recentAppeared(at: 59)
        #expect(vm.visibleRecents.count == 120, "rows of the old end must not load another page")
        vm.recentAppeared(at: 119)
        #expect(vm.visibleRecents.count == 150)
    }

    @Test func `playing from a version queues every recent song, not only the loaded page`() async throws {
        let vm = await recents(150)
        let third = vm.visibleRecents[2]
        let playback = try #require(
            vm.recentPlayback(of: third.version, eraName: third.era.name, songOrdinal: third.songOrdinal)
        )
        #expect(playback.items.count == 150)
        #expect(playback.items[playback.startAt].version == third.version)
        #expect(vm.recentPlayback(of: third.version, eraName: "Era B", songOrdinal: third.songOrdinal) == nil)
    }

    @Test func `a refresh keeps the pages the user had loaded`() async {
        let old = await recents(150)
        old.recentAppeared(at: 59)
        let fresh = await ArtistViewModel.make(artist: old.artist)
        await fresh.adoptUserState(from: old)
        #expect(fresh.visibleRecents.count == 120)
    }
}
