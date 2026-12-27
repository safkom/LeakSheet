#if os(macOS)
import SwiftUI
import Testing

@testable import LeakSheet

@MainActor
struct MacBrowseTests {
    private static let size = CGSize(width: 948, height: 460)
    private static let headHeight: CGFloat = 100

    private struct Offline: Error {}

    private func listed(
        _ name: String, credit: String? = nil, best: Bool? = nil, upToDate: Bool? = nil, workingLinks: Bool? = nil
    ) -> DiscoveryArtist {
        DiscoveryArtist(
            name: name, url: "https://x.example/\(name)", credit: credit, best: best,
            upToDate: upToDate, workingLinks: workingLinks
        )
    }

    private func named(_ count: Int) -> [DiscoveryArtist] { (10..<10 + count).map { listed("Artist \($0)") } }

    private func browse(
        _ model: BrowseViewModel, width: CGFloat = size.width, head: Bool = false, opening: [String] = [],
        onPick: @escaping (DiscoveryArtist) -> Void = { _ in }
    ) async throws -> MacClickHost {
        await model.load()
        return MacClickHost(
            MacBrowsePage(model: model, opening: opening, onPick: onPick) {
                if head { Color(red: 1, green: 0, blue: 0).frame(height: Self.headHeight) }
            } strip: {
                EmptyView()
            },
            size: CGSize(width: width, height: Self.size.height)
        )
    }

    private func showsHead(_ picture: MacPicture) -> Bool {
        let color = picture.color(at: CGPoint(x: 100, y: 50))
        return color.red > 200 && color.green < 60 && color.blue < 60
    }

    @Test func `a click on a tile opens that tracker`() async throws {
        var picked: [String] = []
        let model = BrowseViewModel { [listed("Nova Quill"), listed("Ember Vale")] }
        let host = try await browse(model) { picked.append($0.name) }
        defer { host.close() }
        _ = try await host.picture()
        try await host.click(at: CGPoint(x: 210, y: Self.size.height - 70), count: 1)
        #expect(picked == ["Nova Quill"])
    }

    @Test func `tiles in a row start at the same height and at the page edge`() async throws {
        let model = BrowseViewModel { [listed("Ivo & Lark"), listed("The Paper Lanterns with the Night Choir")] }
        model.searchText = "i"
        let host = try await browse(model)
        defer { host.close() }
        let picture = try await host.picture()
        let starts = [0, 145].map { picture.firstInk(in: CGRect(x: $0, y: 0, width: 130, height: 300)) }
        let first = try #require(starts[0])
        #expect(abs(first.x - 20) <= 0.5 && abs(first.y - 14) <= 0.5)
        #expect(starts[1]?.y == first.y)
    }

    @Test func `results of a search start at the page edge in a column with room to spare`() async throws {
        let model = BrowseViewModel { named(4) }
        model.searchText = "artist"
        let host = try await browse(model, width: 390)
        defer { host.close() }
        let start = try #require(try await host.picture().firstInk(in: CGRect(x: 0, y: 0, width: 390, height: 300)))
        #expect(abs(start.x - 20) <= 0.5)
    }

    @Test(arguments: [(948, 7), (328, 2)] as [(CGFloat, Int)])
    func `the row holds as many tiles as fit`(width: CGFloat, count: Int) async throws {
        let secondRow = CGRect(x: 0, y: 200, width: width, height: 200)
        for (trackers, wraps) in [(count, false), (count + 1, true)] {
            let model = BrowseViewModel { named(trackers) }
            model.searchText = "artist"
            let host = try await browse(model, width: width)
            defer { host.close() }
            #expect((try await host.picture().firstInk(in: secondRow) != nil) == wraps, "\(trackers) trackers")
        }
    }

    @Test func `a search shows only results, from the top`() async throws {
        let model = BrowseViewModel { named(60) + [listed("Nova Quill")] }
        let host = try await browse(model, head: true)
        defer { host.close() }
        #expect(showsHead(try await host.picture()))
        host.scrollToEnd()
        #expect(!showsHead(try await host.picture()))
        model.searchText = "nova"
        let found = try await host.picture()
        let start = try #require(found.firstInk(in: CGRect(origin: .zero, size: Self.size)))
        #expect(!showsHead(found) && abs(start.y - 14) <= 0.5)
        #expect(found.firstInk(in: CGRect(x: 145, y: 0, width: 800, height: 460)) == nil)
        model.searchText = ""
        #expect(showsHead(try await host.picture()))
    }

    @Test func `a list that fails leaves the paste field`() async throws {
        let belowTheLibraryButton = CGRect(x: 0, y: 150, width: 948, height: 300)
        for (model, fails) in [(BrowseViewModel { throw Offline() }, true), (BrowseViewModel { [] }, false)] {
            let host = try await browse(model, head: true)
            defer { host.close() }
            let picture = try await host.picture()
            #expect(showsHead(picture))
            #expect((picture.firstInk(in: belowTheLibraryButton) != nil) == fails)
        }
    }

    // MARK: - Opening a tracker

    private struct LoadingPage: View {
        let model: BrowseViewModel
        let loader: TrackerLoader
        let choice: MacBrowseChoice

        var body: some View {
            MacBrowsePage(model: model, opening: [], onPick: { _ in }) {
                Color(red: 1, green: 0, blue: 0).frame(height: MacBrowseTests.headHeight)
            } strip: {
                MacLoadStrip(choice: choice, loader: loader)
            }
        }
    }

    private let first = MacBrowseChoice(url: "a", name: "Zed Marlow")
    private let second = MacBrowseChoice(url: "b", name: "Mara Okoro")

    @Test func `a tile stops spinning when its load ends, also after a failure`() async {
        let state = MacUIState()
        await state.open(first) {
            #expect(state.openingURLs == ["a"])
            await state.open(second) {
                #expect(state.openingURLs == ["a", "b"])
                return nil
            }
            #expect(state.openingURLs == ["a"])
            return nil
        }
        #expect(state.openingURLs.isEmpty && state.selection == .browse)
        #expect(state.browseChoice == second, "the strip shows the error of the last choice")
    }

    @Test func `the tracker chosen last opens`() async {
        let state = MacUIState()
        await state.open(first) {
            await state.open(second) { "mara-okoro" }
            return "zed-marlow"
        }
        #expect(state.selection == .tracker(slug: "mara-okoro") && state.browseChoice == nil)
    }

    @Test func `a tracker chosen again while it loads opens when that load ends`() async {
        let state = MacUIState()
        await state.open(first) {
            await state.open(second) {
                await state.open(first) {
                    Issue.record("the tracker loads twice")
                    return nil
                }
                return "mara-okoro"
            }
            #expect(state.selection == .browse && state.browseChoice == first)
            return "zed-marlow"
        }
        #expect(state.selection == .tracker(slug: "zed-marlow"))
    }

    @Test(arguments: [["https://x.example/Nova Quill"], []] as [[String]])
    func `the page spins the tile of the tracker that opens`(opening: [String]) async throws {
        let host = try await browse(BrowseViewModel { [listed("Nova Quill"), listed("Ember Vale")] }, opening: opening)
        defer { host.close() }
        _ = try await host.picture()
        #expect(host.shows(NSProgressIndicator.self) == !opening.isEmpty)
    }

    @Test func `a tile that opens shows it`() {
        let tile = { (isOpening: Bool) in
            NSHostingView(rootView: MacTrackerTile(artist: listed("Nova Quill"), isOpening: isOpening) {}
                .frame(width: 118))
        }
        #expect(tile(true).fittingSize == tile(false).fittingSize)
        #expect(tile(false).firstDescendant(of: NSProgressIndicator.self) == nil)
        let host = tile(true)
        host.layoutSubtreeIfNeeded()
        #expect(host.firstDescendant(of: NSProgressIndicator.self) != nil)
    }

    @Test(arguments: ["Zed Marlow", nil] as [String?])
    func `the strip shows the error of the chosen tracker and its name if it is known`(name: String?) {
        let loader = TrackerLoader()
        loader.start("a")
        loader.fail("Tracker not found.")
        let strip = MacLoadStrip(choice: MacBrowseChoice(url: "a", name: name), loader: loader)
        #expect(strip.error == "Tracker not found." && strip.name == name && strip.phase == nil)
        #expect(MacLoadStrip(choice: MacBrowseChoice(url: "b", name: "Mara Okoro"), loader: loader).error == nil)
        #expect(MacLoadStrip(choice: nil, loader: loader).error == nil)
    }

    @Test func `the strip never gives the progress of one tracker the name of another`() async {
        let loader = TrackerLoader()
        loader.start("a")
        await loader.preparing {
            let own = MacLoadStrip(choice: MacBrowseChoice(url: "a", name: "Zed Marlow"), loader: loader)
            let other = MacLoadStrip(choice: MacBrowseChoice(url: "b", name: "Mara Okoro"), loader: loader)
            #expect(own.phase == .preparing && own.name == "Zed Marlow")
            #expect(other.phase == .preparing && other.name == nil)
        }
    }

    @Test func `the error stays in view and covers nothing`() async throws {
        let model = BrowseViewModel { named(60) }
        await model.load()
        let loader = TrackerLoader()
        let host = MacClickHost(
            LoadingPage(model: model, loader: loader, choice: MacBrowseChoice(url: "a", name: "Zed Marlow")),
            size: Self.size
        )
        defer { host.close() }
        func headRows(_ picture: MacPicture) -> [Int] {
            (0..<200).filter {
                let color = picture.color(at: CGPoint(x: 100, y: CGFloat($0)))
                return color.red > 200 && color.green < 60 && color.blue < 60
            }
        }
        #expect(headRows(try await host.picture()).first == 14)
        loader.start("a")
        loader.fail("Tracker not found. Check the link and try again.")
        let failed = try await host.picture()
        let strip = CGRect(x: 0, y: 0, width: 900, height: 24)
        #expect(failed.firstInk(in: strip) != nil)
        #expect(headRows(failed).count == 100 && (headRows(failed).first ?? 0) > 38)
        host.scrollToEnd()
        #expect((try await host.picture()).matches(failed, in: strip))
        model.searchText = "artist 1"
        #expect((try await host.picture()).matches(failed, in: strip))
    }

    @Test func `a tile says all it shows`() {
        let full = listed("Nova Quill", credit: "Demo Editor", best: true, upToDate: false, workingLinks: false)
        #expect(MacTrackerTile.spoken(full) == "Nova Quill, by Demo Editor, best of, outdated, dead links")
        #expect(MacTrackerTile.spoken(listed("Ember Vale", credit: "")) == "Ember Vale")
        #expect(MacTrackerTile.warnings(of: listed("Ember Vale", upToDate: true, workingLinks: true)).isEmpty)
    }

    @Test func `both labels fit on the smallest tile`() {
        let labels = NSHostingView(rootView: MacTrackerWarnings(warnings: ["outdated", "dead links"])).fittingSize
        #expect(labels.width > 0 && labels.width <= 112 - 2 * 6 && labels.height <= 56)
    }
}
#endif
