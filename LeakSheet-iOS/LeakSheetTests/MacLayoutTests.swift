#if os(macOS)
import SwiftUI
import Testing

@testable import LeakSheet

@MainActor
struct MacLayoutTests: SectionSearchFixture {
    private static let halfBorder: CGFloat = 0.5
    private static let filterRow = CGRect(x: 0, y: 0, width: 948, height: 38)
    private static let gapBelowFilters = CGRect(x: 0, y: 39, width: 948, height: 8)
    private static let belowHeader = CGRect(x: 0, y: 90, width: 948, height: 300)

    private func expectFilterRow(in picture: MacPicture, sourceLocation: SourceLocation = #_sourceLocation) {
        let start = picture.firstInk(in: Self.filterRow)
        let isInPlace = start.map { abs($0.x - 20) <= Self.halfBorder && abs($0.y - 14) <= Self.halfBorder }
        #expect(isInPlace == true, "starts at \(String(describing: start))", sourceLocation: sourceLocation)
    }

    private typealias Change = @MainActor (ArtistViewModel) -> Void

    private func model(of artist: Artist, change: Change) async -> ArtistViewModel {
        let model = await ArtistViewModel.make(artist: artist, openingOn: .all, filtersStayInEra: true)
        change(model)
        await model.debounceTask?.value
        await model.filterTask?.value
        return model
    }

    private func page(
        _ artist: Artist? = nil, width: CGFloat = 948, change: Change = { _ in }
    ) async throws -> MacPicture {
        try await picture(of: await model(of: artist ?? starredTracker, change: change), width: width)
    }

    private func picture(of model: ArtistViewModel, width: CGFloat = 948) async throws -> MacPicture {
        let host = MacClickHost(
            MacArtistView(artist: model.artist, viewModel: model)
                .environment(PlayerViewModel(engine: AudioEngine()))
                .environment(FavouritesManager.shared),
            size: CGSize(width: width, height: 400)
        )
        defer { host.close() }
        return try await host.picture()
    }

    @Test(arguments: [948, 328] as [CGFloat])
    func `a filter keeps the header where it was`(width: CGFloat) async throws {
        expectFilterRow(in: try await page(width: width))
        expectFilterRow(in: try await page(width: width) { $0.toggleBestOf() })
    }

    @Test func `the content under the header starts at the same edge`() async throws {
        let edges = [
            try await page(),
            try await page { $0.toggleBestOf() },
            try await page(sectioned([stems])) { $0.selectTab(stems.id) }
        ].map { $0.firstInk(in: Self.belowHeader)?.x }
        #expect(edges.allSatisfy { $0.map { abs($0 - 20) <= Self.halfBorder } ?? false }, "\(edges)")
    }

    @Test func `a single column of covers starts at the left edge`() async throws {
        let model = await model(of: starredTracker) { _ in }
        let host = MacClickHost(
            MacEraGrid(viewModel: model, onSelect: { _ in }, onInfo: { _ in })
                .environment(PlayerViewModel(engine: AudioEngine()))
                .padding(.top, 20)
                .frame(maxHeight: .infinity, alignment: .top)
                .background(Color.lsBackground),
            size: CGSize(width: 368, height: 400)
        )
        defer { host.close() }
        let cover = try #require(try await host.picture().firstInk(in: CGRect(x: 0, y: 0, width: 368, height: 200)))
        #expect(abs(cover.x - 20) <= Self.halfBorder)
    }

    nonisolated enum Page: String, CaseIterable, Sendable {
        case eraCovers, hideSnippets, worstOfWithoutMatch, recent, stems, openEra, openEraBestOf, search, searchInStems

        @MainActor func open(in model: ArtistViewModel) {
            switch self {
            case .eraCovers: break
            case .hideSnippets: model.toggleNoSnippets()
            case .worstOfWithoutMatch: model.toggleWorstOf()
            case .recent: model.toggleRecents()
            case .stems: model.selectTab(model.availableTabs.first?.id)
            case .openEra: model.openEra("Era A")
            case .openEraBestOf:
                model.openEra("Era A")
                model.toggleBestOf()
            case .search: model.searchQuery = "lantern"
            case .searchInStems:
                model.selectTab(model.availableTabs.first?.id)
                model.searchQuery = "lantern"
            }
        }

        @MainActor var header: MacHeaderContent {
            switch self {
            case .eraCovers, .hideSnippets: MacHeaderContent(notices: true, numbers: true)
            case .worstOfWithoutMatch, .recent, .stems: MacHeaderContent(notices: true)
            case .openEra, .openEraBestOf: MacHeaderContent(era: "Era A")
            case .search, .searchInStems: MacHeaderContent()
            }
        }
    }

    @Test(arguments: Page.allCases)
    func `each page shows its own header under a filter row that stays`(page: Page) async throws {
        let model = await model(of: sectioned([stems]), change: page.open)
        #expect(MacArtistView(artist: model.artist, viewModel: model).headerContent == page.header)
        let picture = try await picture(of: model)
        expectFilterRow(in: picture)
        #expect(picture.firstInk(in: Self.gapBelowFilters) == nil)
    }

    @Test func `the filter row is there while the first filter pass runs`() async throws {
        let model = await model(of: starredTracker) { _ in }
        model.content = FilteredContent(state: FilterState())
        model.isFiltering = true
        let picture = try await picture(of: model)
        expectFilterRow(in: picture)
        #expect(picture.firstInk(in: Self.belowHeader) != nil)
    }

    @Test(arguments: [("Era A", ""), (nil, "bright")] as [(String?, String)])
    func `a failed refresh shows on every page`(era: String?, query: String) async throws {
        let model = await model(of: starredTracker) {
            $0.openEra(era)
            $0.searchQuery = query
        }
        let below = CGRect(x: 0, y: 40, width: 948, height: 300)
        let quiet = try #require(try await picture(of: model).firstInk(in: below))
        model.loadNotice = "Refresh failed."
        let picture = try await picture(of: model)
        let notice = try #require(picture.firstInk(in: CGRect(x: 0, y: 40, width: 948, height: 24)))
        #expect((20...22).contains(notice.x) && (44...62).contains(notice.y))
        let content = try #require(picture.firstInk(in: CGRect(x: 0, y: 66, width: 948, height: 300)))
        #expect(content.y >= quiet.y + 12)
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

    private func rootWindow(showing selection: MacSelection, width: CGFloat = 1180) -> NSWindow {
        MacUIState.shared.selection = selection
        let host = NSHostingController(
            rootView: MacRootView()
                .environment(RecentTrackersManager.shared)
                .environment(PlayerViewModel.shared)
                .environment(FavouritesManager.shared)
        )
        host.sceneBridgingOptions = .all
        let window = NSWindow(
            contentRect: CGRect(x: -4000, y: -4000, width: width, height: 760),
            styleMask: [.titled, .resizable, .fullSizeContentView], backing: .buffered, defer: false
        )
        window.isReleasedWhenClosed = false
        window.contentViewController = host
        window.setContentSize(CGSize(width: width, height: 760))
        window.orderFrontRegardless()
        return window
    }

    private func visibleButtons(of window: NSWindow) -> [String] {
        (window.toolbar?.items ?? []).filter(\.isVisible).map(\.label).filter { !$0.isEmpty }
    }

    @Test(arguments: [(1180, false), (900, false), (900, true)] as [(CGFloat, Bool)])
    func `the panel button is the last one and stays when the search opens`(width: CGFloat, panel: Bool) async throws {
        let artist = starredTracker
        let state = MacUIState.shared
        state.store(LoadedTracker(artist: artist, viewModel: ArtistViewModel(artist: artist)))
        state.showInspector = panel
        let window = rootWindow(showing: .tracker(slug: artist.slug), width: width)
        defer {
            window.close()
            state.showInspector = false
            state.forget(slug: artist.slug)
        }
        let button = panel ? "Hide Panel" : "Show Panel"
        let expected = ["Hide Sidebar", "More", button, "Search"]
        #expect(await AudioFixture.waitUntil(.seconds(5)) { visibleButtons(of: window) == expected }, "\(visibleButtons(of: window))")

        state.focusSearchToken += 1
        #expect(await AudioFixture.waitUntil(.seconds(5)) { window.firstResponder is NSTextView })
        try await Task.sleep(for: .milliseconds(500))
        #expect(visibleButtons(of: window) == expected, "\(visibleButtons(of: window))")

        state.selection = .favourites
        #expect(await AudioFixture.waitUntil(.seconds(5)) {
            visibleButtons(of: window) == ["Hide Sidebar", "Smart Shuffle", button]
        }, "\(visibleButtons(of: window))")
    }

    @Test func `the message for no favourites is in the middle`() async throws {
        let stored = FavouritesManager.shared.entries
        FavouritesManager.shared.entries = []
        let window = rootWindow(showing: .favourites)
        defer {
            window.close()
            FavouritesManager.shared.entries = stored
        }
        let page = CGRect(x: 300, y: 80, width: 800, height: 600)
        var top: CGFloat?
        for _ in 0..<40 where top == nil {
            try await Task.sleep(for: .milliseconds(50))
            top = try MacPicture(of: #require(window.contentView)).firstInk(in: page)?.y
        }
        #expect(try #require(top) > 200)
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
