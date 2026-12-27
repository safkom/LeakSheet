#if os(macOS)
import SwiftUI
import Testing

@testable import LeakSheet

@MainActor
struct MacLayoutTests: SectionSearchFixture {
    private static let belowHeader = CGRect(x: 0, y: 90, width: 948, height: 300)

    private func page(
        _ artist: Artist? = nil, width: CGFloat = 948, change: (ArtistViewModel) -> Void = { _ in }
    ) async throws -> MacPicture {
        let artist = artist ?? starredTracker
        let model = await ArtistViewModel.make(artist: artist, openingOn: .all, filtersStayInEra: true)
        change(model)
        await model.filterTask?.value
        let host = MacClickHost(
            MacArtistView(artist: artist, viewModel: model)
                .environment(PlayerViewModel(engine: AudioEngine()))
                .environment(FavouritesManager.shared),
            size: CGSize(width: width, height: 700)
        )
        defer { host.close() }
        return try await host.picture()
    }

    @Test(arguments: [948, 328] as [CGFloat])
    func `a filter keeps the header where it was`(width: CGFloat) async throws {
        let region = CGRect(x: 0, y: 0, width: width, height: 40)
        let grid = try await page(width: width).firstInk(in: region)
        let list = try await page(width: width) { $0.toggleBestOf() }.firstInk(in: region)
        #expect(grid == CGPoint(x: 20, y: 14))
        #expect(list == grid)
    }

    @Test func `the content under the header starts at the same edge`() async throws {
        let edges = [
            try await page(),
            try await page { $0.toggleBestOf() },
            try await page(sectioned([stems])) { $0.selectTab(stems.id) }
        ].map { $0.firstInk(in: Self.belowHeader)?.x }
        let borderHalf: CGFloat = 0.5
        #expect(edges.allSatisfy { $0.map { abs($0 - 20) <= borderHalf } ?? false }, "\(edges)")
    }

    @Test func `covers in a row start at the same height`() async throws {
        let one = [song("Tin Roof", versions: [version("Tin Roof")])]
        let picture = try await page(tracker([
            era("Short", songs: one), era("The Long Winter Sessions with the Ensemble", songs: one)
        ]))
        let tops = [20, 205].map { left in
            picture.firstInk(in: CGRect(x: left, y: 90, width: 160, height: 300))?.y
        }
        #expect(tops[0] != nil && tops[0] == tops[1])
    }

    @Test func `Favourites starts at the same edge`() async throws {
        let stored = FavouritesManager.shared.entries
        defer { FavouritesManager.shared.entries = stored }
        FavouritesManager.shared.entries = [FavouritesManager.FavouriteEntry(
            key: "layout", artistSlug: "nova-vale", artistName: "Nova Vale", sourceUrl: nil,
            eraName: "Era A", eraArt: nil, songBaseName: "Tin Roof", songVersionCount: 1,
            badge: nil, addedAt: Date(timeIntervalSince1970: 0), primaryVersion: nil, primaryVersionName: nil,
            primaryVersionTag: nil, links: nil, quality: nil, availableLength: nil,
            notes: nil, trackLength: nil, leakDate: nil
        )]
        let host = MacClickHost(
            FavouritesView(embedded: true)
                .environment(PlayerViewModel(engine: AudioEngine()))
                .environment(FavouritesManager.shared),
            size: CGSize(width: 948, height: 400)
        )
        defer { host.close() }
        let picture = try await host.picture()
        let name = try #require(picture.firstInk(in: CGRect(x: 0, y: 0, width: 948, height: 24)))
        let row = try #require(picture.firstInk(in: CGRect(x: 0, y: 30, width: 948, height: 60)))
        #expect((20...22).contains(name.x))
        #expect(row.x == 20)
    }
}
#endif
