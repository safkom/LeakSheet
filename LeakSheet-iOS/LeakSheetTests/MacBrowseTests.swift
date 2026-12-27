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
        _ model: BrowseViewModel, width: CGFloat = size.width, head: Bool = false,
        onPick: @escaping (DiscoveryArtist) -> Void = { _ in }
    ) async throws -> MacClickHost {
        await model.load()
        return MacClickHost(
            MacBrowsePage(model: model, opening: [], onPick: onPick) {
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
        let host = try await browse(model)
        defer { host.close() }
        let picture = try await host.picture()
        let starts = [0, 145].map { picture.firstInk(in: CGRect(x: $0, y: 0, width: 130, height: 300)) }
        let first = try #require(starts[0])
        #expect(abs(first.x - 20) <= 0.5 && abs(first.y - 14) <= 0.5)
        #expect(starts[1]?.y == first.y)
    }

    @Test(arguments: [(948, 7), (328, 2)] as [(CGFloat, Int)])
    func `the row holds as many tiles as fit`(width: CGFloat, count: Int) async throws {
        let secondRow = CGRect(x: 0, y: 230, width: width, height: 200)
        for (trackers, wraps) in [(count, false), (count + 1, true)] {
            let host = try await browse(BrowseViewModel { named(trackers) }, width: width)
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
        let host = try await browse(BrowseViewModel { throw Offline() }, head: true)
        defer { host.close() }
        let picture = try await host.picture()
        #expect(showsHead(picture))
        #expect(picture.firstInk(in: CGRect(x: 0, y: 130, width: 948, height: 300)) != nil)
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
